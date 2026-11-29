-- Backend-owned tables + views, applied after the seed schema.sql/load.sql. Idempotent.
ALTER TABLE referral_rules ADD COLUMN IF NOT EXISTS parsed_by text DEFAULT 'seed';
ALTER TABLE referral_rules ADD COLUMN IF NOT EXISTS created_at timestamp;
ALTER TABLE referral_rules ADD COLUMN IF NOT EXISTS clarification text;
CREATE INDEX IF NOT EXISTS passes_to_idx ON passes (to_merchant_id, issued_at);
CREATE INDEX IF NOT EXISTS passes_from_idx ON passes (from_merchant_id, issued_at);
CREATE INDEX IF NOT EXISTS perks_merchant_idx ON perks (merchant_id);
CREATE INDEX IF NOT EXISTS rules_merchant_idx ON referral_rules (merchant_id);
CREATE INDEX IF NOT EXISTS txn_customer_idx ON transactions (customer_id);

-- Passes issued live by this backend (seed passes stay in `passes`).
CREATE TABLE IF NOT EXISTS live_passes (
  pass_id text PRIMARY KEY, session_id text, source_txn_id text,
  from_merchant_id text NOT NULL, to_merchant_id text NOT NULL, customer_id text NOT NULL,
  issued_at timestamp NOT NULL, expires_at timestamp NOT NULL, perk_id text, perk_text text,
  status text NOT NULL DEFAULT 'active',           -- active | redeemed | expired
  redeemed_at timestamp, redeemed_amount_inr int, fee_inr int, redeemed_txn_id text,
  pass_code text UNIQUE NOT NULL, qr_payload text NOT NULL
);
CREATE INDEX IF NOT EXISTS live_passes_cust_idx ON live_passes (customer_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS live_passes_session_idx ON live_passes (session_id);

-- Redemption ledger: one row per SUCCESS payment that redeemed a live pass (= a paid visit).
CREATE TABLE IF NOT EXISTS redemptions (
  redemption_id text PRIMARY KEY, pass_id text UNIQUE NOT NULL, txn_id text UNIQUE NOT NULL,
  to_merchant_id text NOT NULL, from_merchant_id text NOT NULL, customer_id text NOT NULL,
  amount_inr int NOT NULL, fee_inr int NOT NULL, commission_rate numeric NOT NULL, commission_inr numeric NOT NULL,
  redeemed_at timestamp NOT NULL
);

-- Per-pair owner settings: merchant_id's view of partner_id.
CREATE TABLE IF NOT EXISTS partner_settings (
  merchant_id text NOT NULL, partner_id text NOT NULL,
  paused boolean NOT NULL DEFAULT false,
  daily_limit int,                                  -- max passes/day merchant_id accepts from partner_id (NULL = default)
  updated_at timestamp, PRIMARY KEY (merchant_id, partner_id)
);

CREATE TABLE IF NOT EXISTS next_stop_sessions (
  session_id text PRIMARY KEY, txn_id text, customer_id text, paid_merchant_id text, chosen_category text,
  status text NOT NULL, stages jsonb NOT NULL DEFAULT '[]', result jsonb, error text,
  choice text, prompt_id text, created_at timestamp NOT NULL, finished_at timestamp
);

CREATE TABLE IF NOT EXISTS recommendations (
  recommendation_id text PRIMARY KEY, merchant_id text NOT NULL, partner_merchant_id text,
  status text NOT NULL, affects_partner boolean NOT NULL,
  observed_pattern jsonb NOT NULL, proposed_change jsonb NOT NULL, generated_by text NOT NULL,
  created_at timestamp NOT NULL, updated_at timestamp NOT NULL, approved_at timestamp, partner_approved_at timestamp
);

-- All passes (seed + live) with one shape.
CREATE OR REPLACE VIEW v_passes AS
  SELECT p.pass_id, NULL::text AS session_id, p.source_txn_id, p.from_merchant_id, p.to_merchant_id, p.customer_id,
         p.issued_at, p.expires_at, p.perk_id, pk.perk_text, p.status, p.redeemed_at, p.redeemed_amount_inr,
         p.fee_inr, p.redeemed_txn_id, p.pass_code, NULL::text AS qr_payload, false AS live
  FROM passes p LEFT JOIN perks pk ON pk.perk_id = p.perk_id
  UNION ALL
  SELECT pass_id, session_id, source_txn_id, from_merchant_id, to_merchant_id, customer_id, issued_at, expires_at,
         perk_id, perk_text, status, redeemed_at, redeemed_amount_inr, fee_inr, redeemed_txn_id, pass_code, qr_payload, true
  FROM live_passes;

-- All paid visits (a SUCCESS payment that redeemed a pass), seed + live.
CREATE OR REPLACE VIEW v_visits AS
  SELECT t.txn_id, p.redeemed_at AS ts, p.to_merchant_id, p.from_merchant_id, p.customer_id, t.amount_inr, p.pass_id
  FROM passes p JOIN transactions t ON t.txn_id = p.redeemed_txn_id AND t.status = 'SUCCESS'
  WHERE p.status = 'redeemed'
  UNION ALL
  SELECT txn_id, redeemed_at, to_merchant_id, from_merchant_id, customer_id, amount_inr, pass_id FROM redemptions;

-- open at IST local timestamp `at` (dow 0 = Monday; close_min > 1440 = past midnight)
CREATE OR REPLACE FUNCTION is_open(mid text, at timestamp) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (
    SELECT 1 FROM merchant_hours h
    WHERE h.merchant_id = mid AND (
      (h.dow = extract(isodow FROM at)::int - 1
         AND extract(hour FROM at)*60 + extract(minute FROM at) >= h.open_min
         AND extract(hour FROM at)*60 + extract(minute FROM at) <  h.close_min)
      OR (h.dow = (extract(isodow FROM at)::int + 5) % 7
         AND extract(hour FROM at)*60 + extract(minute FROM at) + 1440 < h.close_min)))
$$;
CREATE OR REPLACE FUNCTION perk_of(mid text) RETURNS TABLE (perk_id text, perk_text text) LANGUAGE sql STABLE AS $$
  SELECT perk_id, perk_text FROM perks WHERE merchant_id = mid ORDER BY perk_id LIMIT 1
$$;

-- FK lookups (so wiping/re-seeding the demo rows is fast)
CREATE INDEX IF NOT EXISTS prompts_txn_idx ON next_stop_prompts (txn_id);
CREATE INDEX IF NOT EXISTS prompts_merchant_idx ON next_stop_prompts (merchant_id);
CREATE INDEX IF NOT EXISTS passes_src_txn_idx ON passes (source_txn_id);
CREATE INDEX IF NOT EXISTS passes_red_txn_idx ON passes (redeemed_txn_id);
CREATE INDEX IF NOT EXISTS passes_code_idx ON passes (pass_code);
CREATE INDEX IF NOT EXISTS hours_merchant_idx ON merchant_hours (merchant_id);

-- City-wide: merchants without their own perk get the category default (same texts/ids as search/data.py DEFAULT_PERKS)
CREATE TABLE IF NOT EXISTS default_perks (category text PRIMARY KEY, perk_id text NOT NULL, perk_text text NOT NULL, est_cost_inr int);
INSERT INTO default_perks VALUES
  ('dessert','PDEF-dessert','Free extra topping',12), ('chai','PDEF-chai','Free bun maska with 2 chais',10),
  ('cafe','PDEF-cafe','Free size upgrade',20), ('bakery','PDEF-bakery','Free cookie on bills over Rs 200',15),
  ('restaurant','PDEF-restaurant','Free masala papad',20), ('quick_bites','PDEF-quick_bites','Free extra dip',8),
  ('bar','PDEF-bar','Priority seating',0), ('beverages','PDEF-beverages','Free size upgrade',15)
ON CONFLICT (category) DO UPDATE SET perk_id = EXCLUDED.perk_id, perk_text = EXCLUDED.perk_text, est_cost_inr = EXCLUDED.est_cost_inr;
CREATE OR REPLACE FUNCTION perk_of(mid text) RETURNS TABLE (perk_id text, perk_text text) LANGUAGE sql STABLE AS $$
  SELECT perk_id, perk_text FROM (
    SELECT perk_id, perk_text, 0 AS o FROM perks WHERE merchant_id = mid
    UNION ALL
    SELECT d.perk_id, d.perk_text, 1 FROM default_perks d JOIN merchants m ON m.category = d.category WHERE m.merchant_id = mid
  ) x ORDER BY o, perk_id LIMIT 1
$$;
-- v_passes perk text must also resolve PDEF-* ids
CREATE OR REPLACE VIEW v_passes AS
  SELECT p.pass_id, NULL::text AS session_id, p.source_txn_id, p.from_merchant_id, p.to_merchant_id, p.customer_id,
         p.issued_at, p.expires_at, p.perk_id, pk.perk_text, p.status, p.redeemed_at, p.redeemed_amount_inr,
         p.fee_inr, p.redeemed_txn_id, p.pass_code, NULL::text AS qr_payload, false AS live
  FROM passes p LEFT JOIN perks pk ON pk.perk_id = p.perk_id
  UNION ALL
  SELECT pass_id, session_id, source_txn_id, from_merchant_id, to_merchant_id, customer_id, issued_at, expires_at,
         perk_id, perk_text, status, redeemed_at, redeemed_amount_inr, fee_inr, redeemed_txn_id, pass_code, qr_payload, true
  FROM live_passes;

-- v1.4 merchant dashboard ---------------------------------------------------------------
-- Stored revenue forecasts (one row per computation; reused while < 10 min old).
CREATE TABLE IF NOT EXISTS merchant_revenue_forecasts (
  forecast_id bigserial PRIMARY KEY, merchant_id text NOT NULL, period text NOT NULL,
  period_start date NOT NULL, generated_at timestamp NOT NULL, payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS mrf_lookup_idx ON merchant_revenue_forecasts (merchant_id, period, generated_at DESC);

-- Owner settings that have no home in the seed tables (name/address/category/hours/perk live in merchants/merchant_hours/perks).
CREATE TABLE IF NOT EXISTS merchant_settings (
  merchant_id text PRIMARY KEY,
  phone text, description text,
  perk_active boolean NOT NULL DEFAULT true,
  accept_referrals boolean NOT NULL DEFAULT true,
  default_daily_limit int, max_walk_min int,
  notify_daily_summary boolean NOT NULL DEFAULT true,
  notify_new_referral boolean NOT NULL DEFAULT true,
  payout_upi_id text, settlement_frequency text NOT NULL DEFAULT 'weekly',  -- SIMULATED placeholders
  updated_at timestamp
);
-- perk_of honours perk_active=false (falls back to the category default)
CREATE OR REPLACE FUNCTION perk_of(mid text) RETURNS TABLE (perk_id text, perk_text text) LANGUAGE sql STABLE AS $$
  SELECT perk_id, perk_text FROM (
    SELECT perk_id, perk_text, 0 AS o FROM perks WHERE merchant_id = mid
      AND NOT EXISTS (SELECT 1 FROM merchant_settings s WHERE s.merchant_id = mid AND NOT s.perk_active)
    UNION ALL
    SELECT d.perk_id, d.perk_text, 1 FROM default_perks d JOIN merchants m ON m.category = d.category WHERE m.merchant_id = mid
  ) x ORDER BY o, perk_id LIMIT 1
$$;

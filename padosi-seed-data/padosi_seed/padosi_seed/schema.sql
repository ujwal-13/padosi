-- Padosi seed schema (PostgreSQL 14+ with PostGIS). Times are Asia/Kolkata local, stored as timestamp.
CREATE EXTENSION IF NOT EXISTS postgis;

DROP TABLE IF EXISTS weekly_partner_report, passes, next_stop_prompts, transactions, customers,
  referral_rules, perks, partner_pairs, hourly_busyness, merchant_hours, merchants CASCADE;

CREATE TABLE merchants (
  merchant_id      text PRIMARY KEY,
  name             text NOT NULL,
  establishment    text,            -- raw Zomato establishment / OSM amenity|shop
  cuisines         text,
  lat              double precision NOT NULL,
  lon              double precision NOT NULL,
  locality         text,
  address          text,
  avg_cost_for_two numeric,
  price_range      int,
  rating           numeric,
  votes            int,
  source           text,            -- zomato_2019 | osm | zomato_2019+osm
  zomato_res_id    bigint,
  osm_id           text,
  category         text NOT NULL,   -- restaurant|quick_bites|cafe|chai|dessert|bakery|bar|beverages
  hours_source     text,            -- parsed | category_default
  avg_ticket_inr   int,
  lane_id          text,            -- demo lane (bandra_west, lower_parel, andheri_lokhandwala) or NULL
  enrolled         boolean,         -- joined Padosi
  hours_text       text,            -- original opening-hours text
  geom             geography(Point, 4326) GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography) STORED
);
CREATE INDEX merchants_geom_idx ON merchants USING gist (geom);
CREATE INDEX merchants_lane_idx ON merchants (lane_id);

CREATE TABLE merchant_hours (       -- one row per open interval; close_min > 1440 means past midnight
  merchant_id text REFERENCES merchants, dow smallint, open_min int, close_min int
);
CREATE INDEX ON merchant_hours (merchant_id, dow);

CREATE TABLE hourly_busyness (      -- 0..1, 1 = that merchant's busiest hour (lane merchants only)
  merchant_id text REFERENCES merchants, weekday_type text, hour smallint, busyness numeric,
  PRIMARY KEY (merchant_id, weekday_type, hour)
);

CREATE TABLE partner_pairs (        -- directed A -> B candidates within 500 m, precomputed scores
  merchant_a text REFERENCES merchants, merchant_b text REFERENCES merchants, lane_id text,
  distance_m numeric, walk_min numeric, category_affinity numeric, hour_fit numeric, match_score numeric,
  PRIMARY KEY (merchant_a, merchant_b)
);

CREATE TABLE perks (
  perk_id text PRIMARY KEY, merchant_id text REFERENCES merchants, perk_text text,
  est_cost_inr int, cost_share_of_ticket numeric
);

CREATE TABLE referral_rules (       -- owner's plain-language rule + parsed JSON the matcher enforces
  rule_id text PRIMARY KEY, merchant_id text REFERENCES merchants, rule_text text, rule_json jsonb
);

CREATE TABLE customers (
  customer_id text PRIMARY KEY, home_lane text, age_group text, padosi_affinity numeric
);

CREATE TABLE transactions (         -- simulated Paytm ledger
  txn_id text PRIMARY KEY, merchant_id text REFERENCES merchants, ts timestamp, amount_inr int,
  customer_id text REFERENCES customers, payment_method text, status text,
  source text,                      -- organic | padosi_referral
  pass_id text, paid_via_paytm_app boolean
);
CREATE INDEX ON transactions (merchant_id, ts);

CREATE TABLE next_stop_prompts (    -- every "Next stop?" success screen shown
  prompt_id text PRIMARY KEY, txn_id text REFERENCES transactions, merchant_id text REFERENCES merchants,
  customer_id text, shown_at timestamp, options text, choice text, matched_merchant_id text,
  fallback_used boolean, pass_id text
);

CREATE TABLE passes (               -- one-time passes issued; redeemed by paying at the partner
  pass_id text PRIMARY KEY, source_txn_id text REFERENCES transactions,
  from_merchant_id text REFERENCES merchants, to_merchant_id text REFERENCES merchants,
  customer_id text, issued_at timestamp, expires_at timestamp, perk_id text, status text,
  redeemed_at timestamp, redeemed_amount_inr int, fee_inr int, redeemed_txn_id text, pass_code text
);

CREATE TABLE weekly_partner_report (
  week_start date, receiving_merchant_id text REFERENCES merchants, sending_merchant_id text REFERENCES merchants,
  paid_visits int, revenue_inr int, fees_inr int
);

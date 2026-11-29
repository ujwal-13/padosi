# Padosi backend API — v1.4

Base URL: `http://localhost:3000` (Android emulator: `http://10.0.2.2:3000`). JSON everywhere, CORS open.
Backend code: `padosi-ai/backend/` (Node + Fastify + Postgres/PostGIS). Times are **IST local** strings `YYYY-MM-DD HH:MM:SS`.
Money is in ₹ (`*_inr`), numbers, may carry 2 decimals for commission.

## Changelog
- **v1.4** (additive): customer `GET /me/savings` (see 8); merchant dashboard: stored revenue forecast `GET /merchant/forecast`, `GET /merchant/forecast/history`,
  referral earnings detail `GET /merchant/referrals/earnings`, shop settings `GET/PATCH /merchant/settings` (see Merchant).
- **v1.3** (additive): customer spend views for the voice agent: `GET /me/spend`, `GET /me/payments` (see 6, 7).
- **v1.2** (additive): **city-wide**, matching search CONTRACT v1.3. Every payment goes to the agent (Mulund/Casserts
  included), and any Mumbai merchant can send or receive (config `ENROLLED_ONLY=false`). The backend falls back to its local
  pick when the agent errors, takes more than 40 s, or returns no suggestions (`agent_error`: `agent_returned_no_suggestions`).
  Merchants without their own perk get a category default: `perk.perk_id` like `PDEF-dessert`, and `perk.is_default: true`
  on agent-sourced suggestions.
  Only pilot partners (seed `enrolled`) get `pass_ready: true`. Other shops can still be suggested, but
  `POST /passes` for them returns `409 not_pass_ready` (backend config `PASSES_PILOT_ONLY=true`, the default).
- **v1.1** (additive, nothing renamed): `POST /payments` response adds `pass_error` (why a given `pass_code` was not
  applied; the payment itself still goes through). Next-stop `result` adds `agent_mode` and, on fallback, `agent_error`.
  Recommendation `proposed_change` adds `type`. `GET /merchant/recommendation` can return `404 no_recommendation`.
  `PATCH /merchant/partners/:id` accepts `{"daily_limit": null}` (back to default 20) and `{"paused": bool}`.
  Empty JSON bodies are accepted on every POST.
- **v1.0** — first stable version.

## Auth (demo only, no passwords)
| Who | Header | Fallback (for EventSource / browser links) |
|---|---|---|
| Customer | `X-Customer-Id: C000123` | `?customer_id=C000123` |
| Merchant | `X-Merchant-Id: M90001` | `?merchant_id=M90001` |

Unknown customer ids are auto-created. Missing header on a protected route → `401 {"error":"missing_customer_id"}`.

**Errors** always look like `{"error":"code","message":"human text"}` with a 4xx/5xx status.

## Demo ids
- Demo merchant: **`M90001` Casserts** (dessert café, Mulund West) + neighbours `M90002`–`M90007`. Demo customer for Mulund: `C900001`.
- Real lanes (customer flow, the live agent knows these): bandra_west paid merchants `M00096`, `M00417`, `M00748`, `M01506`, `M00945`, `M03047`; demo customer `C000000`.
- `GET /demo/personas` returns these lists.

---
## Customer flow

### 1. `GET /merchants?lane=bandra_west&q=cafe&limit=20` — shops to "pay" at
Also `lane=mulund`. Response:
```json
{"merchants":[{"merchant_id":"M00096","name":"Bombay Salad Co","category":"cafe","locality":"Bandra West",
  "lat":19.06,"lon":72.83,"enrolled":true,"open_now":true,"avg_ticket_inr":450,"perk_text":"Free cookie"}]}
```
`GET /merchants/:id` → one merchant plus `hours` (`[{"dow":0,"open":"08:00","close":"23:00"}]`, dow 0 = Monday) and `perk`.

### 2. `POST /payments` — simulate a Paytm payment (customer)
```json
{"merchant_id":"M00096","amount_inr":420,"pass_code":"PDS-7F3A1C","status":"SUCCESS","next_stop":true}
```
`pass_code` optional (if omitted, the customer's newest active pass for this merchant is used). `status` optional,
`"FAILED"` simulates a failed payment (never redeems). `next_stop` default true.
Response `201`:
```json
{"txn":{"txn_id":"TL1A2B3C4D","merchant_id":"M00096","merchant_name":"Bombay Salad Co","amount_inr":420,
        "status":"SUCCESS","source":"padosi_referral","ts":"2026-11-29 19:02:11","pass_id":"PL5E6F7A8B"},
 "redeemed_pass":{"pass_id":"PL5E6F7A8B","pass_code":"PDS-7F3A1C","status":"redeemed","from_merchant_id":"M00417",
        "to_merchant_id":"M00096","perk_text":"Free cookie","redeemed_amount_inr":420},
 "pass_error":null,
 "next_stop":{"session_id":"ns_8c1f0e","status":"pending",
        "events_url":"/next-stop/ns_8c1f0e/events","poll_url":"/next-stop/ns_8c1f0e"}}
```
`redeemed_pass` is `null` when no pass applied. `pass_error` is `null` or e.g.
`{"error":"pass_redeemed","message":"That pass is already redeemed"}` (codes: `pass_not_found`, `pass_not_yours`,
`pass_wrong_merchant`, `pass_redeemed`, `pass_expired`). `next_stop` is `null` for failed payments or `next_stop:false`.
**Only a SUCCESS payment at the pass's partner counts as a visit.** Claiming a pass alone never does.

### 3. Next stop — the AI call (10–25 s), with stages
The payment already started a session. To re-ask with a chip, create a new session:
`POST /next-stop` `{"txn_id":"TL1A2B3C4D","chosen_category":"dessert","exclude_merchant_ids":[]}` → `202 {"session_id":"ns_9d2a11","status":"pending","events_url":"...","poll_url":"..."}`

**SSE** `GET /next-stop/:session_id/events` (text/event-stream). Events, in order (replayed if you connect late):
```
event: stage
data: {"stage":"finding_nearby","label":"Finding nearby shops","detail":"14 shops within 500 m","t_ms":40}

event: stage
data: {"stage":"checking_open","label":"Checking who's open","detail":"9 open right now","t_ms":900}

event: stage
data: {"stage":"picking_perk","label":"Picking your perk","detail":null,"t_ms":1800}

event: result
data: { ...result object below... }
```
On failure: `event: error` `data: {"error":"agent_failed","message":"..."}` (rare — the backend falls back to a local pick).
Heartbeat comments (`: ping`) every 10 s.

**Polling** `GET /next-stop/:session_id`:
```json
{"session_id":"ns_8c1f0e","status":"pending","stage":"checking_open",
 "stages":[{"stage":"finding_nearby","label":"Finding nearby shops","detail":"14 shops within 500 m","t_ms":40}],
 "result":null}
```
`status`: `pending | done | error`. When `done`, `result` is:
```json
{"headline":"Next stop? Melting Morsels is right around the corner",
 "chips":[{"category":"dessert","label":"Dessert"},{"category":"chai","label":"Chai"},{"category":"skip","label":"Skip"}],
 "suggestions":[{"merchant_id":"M00374","name":"Melting Morsels","category":"dessert","lat":19.06,"lon":72.83,
   "walk_min":0.9,"distance_m":65,"busyness_now":0.13,"perk":{"perk_id":"P0042","text":"Free waffle cone upgrade"},
   "reason":"Dessert stop - right next door, no wait right now","confidence":0.88,"pass_ready":true}],
 "pass_ready":true,"partner_merchant_id":"M00374","referrals_paused":false,"rules_applied":["..."],
 "source":"agent","agent_mode":"llm_tools","latency_ms":14210}
```
`source`: `agent` (the :8002 agent answered) or `local_fallback` (agent down, slower than 40 s, or it
returned no suggestions; then `agent_error` says why). `agent_mode` is the agent's own path
(`llm_tools | llm_json | fallback`). Partners that paused this shop / are at their daily limit are already excluded.
`suggestions` can be empty (then show `headline` politely). The `skip` chip is always last.

`POST /next-stop/:session_id/skip` → `{"ok":true}` (records the Skip).

### 4. `POST /passes` — pick a suggestion → one-time pass
```json
{"session_id":"ns_8c1f0e","merchant_id":"M00374"}
```
Response `201`:
```json
{"pass_id":"PL5E6F7A8B","pass_code":"PDS-7F3A1C","status":"active",
 "qr_payload":"padosi://pass/PL5E6F7A8B?code=PDS-7F3A1C&to=M00374&exp=20261129220211&sig=3f9a0c1d",
 "from_merchant":{"merchant_id":"M00096","name":"Bombay Salad Co"},
 "to_merchant":{"merchant_id":"M00374","name":"Melting Morsels","category":"dessert","lat":19.06,"lon":72.83,"walk_min":0.9},
 "perk":{"perk_id":"P0042","text":"Free waffle cone upgrade"},
 "issued_at":"2026-11-29 19:02:30","expires_at":"2026-11-29 22:02:30"}
```
Errors: `404 session_not_found`, `400 not_suggested` (merchant wasn't in that session's suggestions),
`409 pass_already_issued` (one pass per session; body also has `pass`), `409 partner_paused`,
`409 daily_limit_reached`, `409 partner_closed`, `409 not_pass_ready` (shop isn't a Padosi pilot partner).

### 5. `GET /me/passes?status=active` — my passes
`status` optional: `active | redeemed | expired`. Response `{"passes":[ <pass object as above, plus "redeemed_at","redeemed_amount_inr"> ]}`.
`GET /passes/:pass_code` → one pass (merchant scan / deep link; any caller).

### 6. `GET /me/spend?period=week` — my spending (voice agent)
Totals over the customer's own (simulated) Paytm payments. `period`: `today | yesterday | week | last_week | month |
last_month | last_7_days | last_30_days | all` (IST; week starts Monday; default `week`). Optional `category`
(`dessert`, `chai`, …), `merchant` (name substring or `M…` id), `as_of=YYYY-MM-DD`.
```json
{"customer_id":"C900001","period":"week","range":{"from":"2026-11-23 00:00:00","to":"2026-11-30 00:00:00"},
 "filters":{"category":null,"merchant":null},"total_inr":6461,"count":19,"failed_count":0,"biggest_payment_inr":671,
 "avg_payment_inr":340,"first_payment_at":"2026-11-23 14:02:56","last_payment_at":"2026-11-29 14:14:11",
 "top_categories":[{"category":"restaurant","total_inr":3921,"count":6}],
 "top_merchants":[{"merchant_id":"M90004","name":"Spice Route Kitchen","category":"restaurant","total_inr":3921,"count":6}],
 "by_day":[{"day":"2026-11-23","total_inr":317,"count":2}],"data_through":"2026-11-29 14:14:11",
 "note":"Simulated Paytm payments (demo data). Totals count SUCCESS payments only."}
```
`total_inr`/`count` count SUCCESS payments only; `failed_count` = the rest. `data_through` = the customer's latest payment
(real-lane seed customers end on 22 Nov 2026).

### 7. `GET /me/payments?limit=5&period=all` — my recent payments
Newest first, `limit` 1–50 (default 5), same `period`/`category`/`merchant` filters (default period `all`).
`{"customer_id":"C900001","period":"all","range":{...},"payments":[{"txn_id":"TL1DEC0E93","ts":"2026-11-29 14:14:11",
"amount_inr":650,"status":"SUCCESS","merchant_id":"M90004","merchant_name":"Spice Route Kitchen","category":"restaurant",
"locality":"Mulund West","payment_method":"UPI","source":"organic","pass_id":null}],"note":"..."}`

### 8. `GET /me/savings?period=month` — what Padosi passes saved me
Same `period`/`as_of` values as `/me/spend`. Estimated value of the perks on passes I redeemed:
`{"customer_id":"C900001","period":"month","range":{...},"total_saved_inr":25,"passes_used":2,
"by_shop":[{"merchant_id":"M90001","merchant_name":"Casserts","passes_used":1,"saved_inr":15}],"items":[{"pass_id":"PL8ED701A0","pass_code":"PDS-9CB68B",...,"saved_inr":10}]}`

---
## Merchant (header `X-Merchant-Id`)
Periods: `period=today|week|month` (IST; week starts Monday). Optional `as_of=2026-11-22` to look at a past day
(real-lane seed data covers 26 Oct – 22 Nov 2026; Casserts data is generated up to "now").

### `GET /merchant/me`
`{"merchant_id":"M90001","name":"Casserts","category":"dessert","locality":"Mulund West","lat":..,"lon":..,"open_now":true,"perk":{...},"hours":[...]}`

### `GET /merchant/summary?period=week`
```json
{"period":"week","range":{"from":"2026-11-23 00:00:00","to":"2026-11-30 00:00:00"},
 "sent_to_me":{"label":"Customers sent to my shop","passes_claimed":41,"purchases_completed":27,"sales_inr":8940,
   "by_partner":[{"merchant_id":"M90004","name":"Spice Route Kitchen","passes_claimed":22,"purchases_completed":16,"sales_inr":5310}]},
 "sent_by_me":{"label":"Customers I sent to neighbours","passes_claimed":18,"purchases_completed":9,"sales_inr":3120,
   "by_partner":[ ... ]}}
```
`passes_claimed` = passes issued in the period; `purchases_completed` = SUCCESS payments that redeemed a pass in the period.

### `GET /merchant/money?period=month`
```json
{"period":"month","range":{...},
 "assumptions":{"commission_rate":0.05,"fee_per_paid_visit_inr":5,
   "note":"ASSUMPTION: receiving shop pays 5% referral commission to the sending shop + ₹5 platform fee per paid visit"},
 "sales_from_referrals":{"total_inr":8940,"count":27,"transactions":[{"txn_id":"TC000123","ts":"...","amount_inr":340,"partner_merchant_id":"M90004","partner_name":"Spice Route Kitchen","pass_id":"PC000045"}]},
 "commission_paid":{"total_inr":447.0,"count":27,"transactions":[{"txn_id":"TC000123","ts":"...","base_amount_inr":340,"amount_inr":17.0,"partner_merchant_id":"M90004","partner_name":"..."}]},
 "commission_earned":{"total_inr":156.0,"count":9,"transactions":[ ...same shape, partner = shop that received... ]},
 "platform_fees":{"total_inr":135,"count":27,"transactions":[{"txn_id":"TC000123","ts":"...","amount_inr":5,"partner_merchant_id":"M90004","partner_name":"..."}]},
 "net_inr":8514.0}
```
Every `total_inr` equals the sum of its `transactions[].amount_inr`. `net_inr = sales − commission_paid + commission_earned − platform_fees`.

### Partners
- `GET /merchant/partners` →
```json
{"partners":[{"merchant_id":"M90004","name":"Spice Route Kitchen","category":"restaurant","distance_m":180,"walk_min":2.4,
  "open_now":true,"perk_text":"Free masala papad","paused":false,"daily_limit":8,"they_paused_me":false,
  "week":{"sent_to_me":16,"sent_by_me":4}}]}
```
- `GET /merchant/partners/:id` → partner object + `hours`, `perk`, `today: {"passes_from_them":3,"daily_limit":8}`, `recent_visits:[...]`.
- `POST /merchant/partners/:id/pause` / `POST /merchant/partners/:id/resume` → updated partner object.
  Pause = I neither send customers to them nor accept passes from them.
- `PATCH /merchant/partners/:id` `{"daily_limit":12}` → updated partner object (max passes per day I accept from them;
  `null` = default 20). Pass issuance returns `409 daily_limit_reached` once today's passes from that shop hit it.

### AI recommendation (one at a time)
`GET /merchant/recommendation` →
```json
{"recommendation_id":"RC1a2b3c","status":"proposed","affects_partner":true,"partner_merchant_id":"M90004","partner_name":"Spice Route Kitchen",
 "observed_pattern":{"text":"Spice Route Kitchen hit your 8/day cap on 6 of the last 14 days; 72% of their passes became purchases, mostly 20:00–22:00.",
   "evidence":{"days_at_cap":6,"days_observed":14,"redemption_rate":0.72,"peak_window":"20:00-22:00","purchases_30d":58}},
 "proposed_change":{"type":"raise_limit_joint_offer","text":"Raise the cap to 15/day and offer 'Free topping' to their diners 20:00–22:00; send your late customers back to them.",
   "terms":{"daily_limit":15,"perk_text":"Free topping","window":"20:00-22:00","reciprocal":true}},
 "generated_by":"rules","created_at":"...","updated_at":"..."}
```
`status`: `proposed | awaiting_partner_approval | active | rejected`. `type`: `raise_limit_joint_offer | joint_offer | pause_partner`
(only `pause_partner` affects just my shop). `404 no_recommendation` when there's not enough activity yet.
- `PATCH /merchant/recommendation/:id` `{"terms":{"daily_limit":12}}` → owner edits (merged; `proposed_change.text` regenerated).
- `POST /merchant/recommendation/:id/approve` → `active` if only my shop is affected, else `awaiting_partner_approval`.
- `POST /merchant/recommendation/:id/reject` → `rejected` (next GET produces a fresh one when possible).
- `POST /demo/recommendation/:id/partner-approve` (no auth) → `active`; terms applied (my `daily_limit` for that partner,
  and both shops un-paused for each other when `reciprocal`).

### Referral rules (plain language)
- `GET /merchant/rules` → `{"rules":[{"rule_id":"R9001","rule_text":"Don't send to other dessert shops","rule_json":{"block_categories":["dessert"]},"parsed_by":"seed"}]}`
- `POST /merchant/rules` `{"text":"raat 9 baje ke baad sirf chai wale ko bhejo"}` →
  `201 {"rule_id":"RL3f2a","rule_text":"...","rule_json":{"active_hours":[21,24],"allow_categories":["chai"]},"parsed_by":"llm","clarification":null}`
  `parsed_by`: `llm | heuristic`. If the text can't be understood: `422 {"error":"unclear_rule","clarification":"Which shops should..."}`.
  JSON keys (same as search service): `block_categories`, `allow_categories`, `max_distance_m`, `partner_open_after`, `active_hours`, `blocked_hours`, `accept_hours`.
- `DELETE /merchant/rules/:rule_id` → `{"ok":true}`

### Revenue forecast (stored) — v1.4
`GET /merchant/forecast?period=week|month` (default `week`; `refresh=1` forces a new computation).
A forecast is computed only from this shop's `transactions` (SUCCESS) and paid referral visits (`v_visits`), stored in
`merchant_revenue_forecasts`, and reused while it is less than 10 minutes old (`cached: true`).
```json
{"merchant_id":"M90001","period":"week","range":{"from":"2026-11-23 00:00:00","to":"2026-11-30 00:00:00"},
 "as_of":"2026-11-29 18:23:01","forecast_id":12,"cached":false,"generated_at":"2026-11-29 18:23:01",
 "assumptions":{"commission_rate":0.05,"fee_per_paid_visit_inr":5,"note":"ASSUMPTION: ..."},
 "actual_to_date":{"total_sales_inr":21450,"transactions":63,"referral_sales_inr":8940,"referral_visits":27,
   "commission_earned_inr":156.0,"commission_paid_inr":447.0,"platform_fees_inr":135,
   "padosi_net_inr":8514.0,"net_inr":21024.0},
 "projected_total":{"total_sales_inr":24900,"referral_sales_inr":10300,"referral_visits":31,
   "commission_earned_inr":180.5,"commission_paid_inr":515.0,"platform_fees_inr":155,
   "padosi_net_inr":9810.5,"net_inr":24410.5,
   "method":"Remaining days = average of the same weekday over the previous 4 weeks, scaled by this period's run rate (1.08 = the period's last 6 completed day(s) vs the same weekday in the 4 weeks before each, clamped 0.5-1.5). Actual sales so far + projection for the rest."},
 "low":{"total_sales_inr":23700,"net_inr":23210.5},
 "high":{"total_sales_inr":26100,"net_inr":25610.5},
 "run_rate":1.08,"days_elapsed":6,"days_remaining":0,"history_weeks":4,
 "daily":[{"date":"2026-11-23","kind":"actual","amount_inr":3120,"actual_inr":3120,"projected_inr":null,"referral_sales_inr":1260},
          {"date":"2026-11-29","kind":"partial","amount_inr":3500,"actual_inr":2950,"projected_inr":3500,"referral_sales_inr":1100},
          {"date":"2026-11-30","kind":"projected","amount_inr":3400,"actual_inr":null,"projected_inr":3400,"referral_sales_inr":1400}]}
```
- `actual_to_date` covers `range.from` → now. Its referral numbers use exactly the same rules as `/merchant/money` for the
  same period: `referral_sales_inr` = `sales_from_referrals.total_inr`; `commission_earned_inr`, `commission_paid_inr`,
  `platform_fees_inr` = the matching `total_inr`; `padosi_net_inr` = `money.net_inr`.
  `total_sales_inr` = all SUCCESS payments at my shop (organic + referred). `net_inr = total_sales − commission_paid + commission_earned − platform_fees`.
- `projected_total` = the whole period (actual so far + projection for the rest of today and the remaining days).
  `commission_paid_inr` = 5% of projected referral sales, `platform_fees_inr` = ₹5 × projected referral visits.
- `low`/`high`: projection ± 1 standard deviation of the same-weekday history (low never below actual so far).
- `daily[]`: one row per day of the period. `kind`: `actual` (past day), `partial` (today: `actual_inr` so far,
  `projected_inr` = expected full day, `amount_inr` = the larger), `projected` (future day). Plot `amount_inr`.
  `referral_sales_inr` is actual for past days, projected for future days.
- `days_elapsed` = completed days of the period, `days_remaining` = full days after today (today itself is `partial`).
  `run_rate` = the period's last ≤7 completed days vs the same weekday in the 4 weeks before each (1 if none yet).
- `400 bad_period` for anything other than `week|month`.

`GET /merchant/forecast/history?period=week&limit=50` — stored snapshots, newest first (so the chart can show how the projection moved):
```json
{"merchant_id":"M90001","period":"week","snapshots":[{"forecast_id":12,"generated_at":"2026-11-29 18:23:01",
  "period_start":"2026-11-23","period_end":"2026-11-30","actual_total_sales_inr":21450,"projected_total_sales_inr":24900,
  "low_total_sales_inr":23700,"high_total_sales_inr":26100,"projected_net_inr":24410.5,"projected_referral_sales_inr":10300,
  "projected_commission_earned_inr":180.5,"run_rate":1.08}]}
```
Optional `period_start=YYYY-MM-DD` keeps only snapshots for that period. `limit` 1–200 (default 50).

### Referral earnings detail — v1.4
`GET /merchant/referrals/earnings?period=today|week|month` (default `week`; optional `as_of`). Same data and assumptions as
`/merchant/money` (5% commission, ₹5 platform fee per paid visit paid by the receiving shop); the totals match it exactly.
```json
{"merchant_id":"M90001","period":"week","range":{"from":"...","to":"..."},
 "assumptions":{"commission_rate":0.05,"fee_per_paid_visit_inr":5,"note":"..."},
 "totals":{"sent_by_me":{"passes_issued":18,"paid_visits":9,"partner_sales_inr":3120,"commission_earned_inr":156.0},
           "sent_to_me":{"passes_issued":41,"paid_visits":27,"sales_inr":8940,"commission_paid_inr":447.0,"platform_fees_inr":135},
           "net_commission_inr":-426.0},
 "sent_by_me":[{"txn_id":"TC000123","ts":"2026-11-28 20:14:00","pass_id":"PC000045","pass_issued_at":"2026-11-28 19:40:00",
   "customer_id":"C900012","partner_merchant_id":"M90004","partner_name":"Spice Route Kitchen",
   "amount_spent_inr":340,"commission_earned_inr":17.0}],
 "sent_to_me":[{"txn_id":"...","ts":"...","pass_id":"...","pass_issued_at":"...","customer_id":"...",
   "partner_merchant_id":"M90004","partner_name":"Spice Route Kitchen","amount_inr":340,"commission_paid_inr":17.0,"platform_fee_inr":5}],
 "by_partner":[{"merchant_id":"M90004","name":"Spice Route Kitchen",
   "sent_by_me":{"passes_issued":4,"paid_visits":3,"partner_sales_inr":1020,"commission_earned_inr":51.0},
   "sent_to_me":{"passes_issued":22,"paid_visits":16,"sales_inr":5310,"commission_paid_inr":265.5,"platform_fees_inr":80},
   "net_commission_inr":-294.5}]}
```
- Lists are newest first. Totals: `commission_earned_inr` = `money.commission_earned.total_inr`; `commission_paid_inr` =
  `money.commission_paid.total_inr`; `platform_fees_inr` = `money.platform_fees.total_inr`; `sent_to_me.sales_inr` =
  `money.sales_from_referrals.total_inr`. `net_commission_inr = commission_earned − commission_paid − platform_fees`.
- `passes_issued` = passes issued in the period (as in `/merchant/summary`). `by_partner` sorted by total paid visits.

### Settings — v1.4
`GET /merchant/settings` →
```json
{"merchant_id":"M90001",
 "profile":{"display_name":"Casserts","phone":null,"address":"...","locality":"Mulund West","category":"dessert","description":null},
 "hours":[{"dow":0,"closed":false,"open":"12:00","close":"23:59","past_midnight":false,
           "slots":[{"open":"12:00","close":"15:30","past_midnight":false},{"open":"19:00","close":"23:59","past_midnight":false}]},
          {"dow":6,"closed":true,"open":null,"close":null,"past_midnight":false,"slots":[]}],
 "perk":{"perk_id":"P9001","text":"Free extra scoop","active":true,"is_default":false},
 "referrals":{"accept_referrals":true,"default_daily_limit":20,"max_walk_min":8},
 "notifications":{"daily_summary":true,"new_referral_alerts":true},
 "payout":{"upi_id":null,"settlement_frequency":"weekly","simulated":true,"note":"SIMULATED placeholder - no real payouts"},
 "categories":["restaurant","quick_bites","cafe","chai","dessert","bakery","bar","beverages"],
 "updated_at":"2026-11-29 18:40:00"}
```
`hours` always has 7 rows, dow 0 = Monday. `slots` = the real opening slots (split shifts, e.g. lunch + dinner);
`open`/`close` = first open / last close of the day. `close` may be past midnight (e.g. `"01:30"` with `past_midnight:true`).
`updated_at` is `null` until the first PATCH.

`PATCH /merchant/settings` — send any subset (deep-merged); returns the full settings object as above.
```json
{"profile":{"display_name":"Casserts Mulund","phone":"+91 98200 12345","description":"Waffles & sundaes"},
 "hours":[{"dow":0,"open":"11:00","close":"23:30"},{"dow":1,"closed":true},
          {"dow":2,"slots":[{"open":"12:00","close":"15:30"},{"open":"19:00","close":"23:59"}]}],
 "perk":{"text":"Free extra scoop","active":false},
 "referrals":{"accept_referrals":false,"default_daily_limit":12,"max_walk_min":6},
 "notifications":{"daily_summary":false},
 "payout":{"upi_id":"casserts@paytm","settlement_frequency":"daily"}}
```
Validation (`400 {"error":"bad_settings","message":"..."}`): `display_name` 2–80 chars; `phone` null or 10–15 digits
(`+`, spaces, `-` allowed); `category` one of `categories`; `description` null or ≤ 300 chars; `address`/`locality` ≤ 200;
`hours[]` items need `dow` 0–6 and either `closed:true`, `open`/`close` as `HH:MM` (one slot), or `slots` (1–4
non-overlapping `{open, close}`); close earlier than open = past midnight; only the days you send change, and a day you
send is replaced completely (send `slots` to keep a split shift); `perk.text` 3–80 chars; `default_daily_limit` integer 0–100;
`max_walk_min` integer 1–30; booleans must be booleans; `upi_id` null or `name@handle`;
`settlement_frequency` `daily|weekly|monthly`. Unknown keys → 400.

Effects (kept consistent everywhere): `display_name`/`address`/`locality`/`category` and `hours` update the merchant
itself, so `/merchant/me`, `/merchants/:id` and suggestions show them. `perk.text` updates the shop's own perk
(created if it only had the category default); `active:false` = customers get the category default perk instead.
`accept_referrals:false` = no new passes are issued to my shop (excluded like a paused partner).
`default_daily_limit` = the daily cap I apply to partners without their own `daily_limit` (also shown in
`/merchant/partners`). `max_walk_min`, notifications and payout are stored preferences (payout is a SIMULATED
placeholder; nothing is paid out).

---
## Misc
- `GET /health` → `{"status":"ok","db":"ok","agent":"ok|down"}`
- `GET /demo/personas` → `{"customers":[...],"merchants":[...]}`
- `POST /demo/reset` → removes everything created live (payments, passes, sessions); seed data stays.

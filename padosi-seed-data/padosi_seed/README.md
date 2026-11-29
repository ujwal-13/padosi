# Padosi seed data (Mumbai)

Real Mumbai merchants, plus a **simulated** Paytm ledger with the Padosi "Next stop?" flow on top.
Covers 4 weeks (26 Oct to 22 Nov 2026, IST). Weeks 1–2 are a baseline with no Padosi. Padosi goes live on 9 Nov, so the demo can show the before/after change.

## What's in `seed/`
| File | Rows | What |
|---|---|---|
| merchants.csv | 4,062 | Mumbai food merchants: name, category, lat/lon, locality, rating, cost, `lane_id`, `enrolled`, original hours text |
| merchant_hours.csv | ~31k | Open intervals per day of week (`close_min` > 1440 means the merchant closes after midnight) |
| hourly_busyness.csv | 9,648 | 0–1 busyness per hour (weekday/weekend) for the 201 lane merchants |
| partner_pairs.csv | 11,834 | Directed pairs A → B within 500 m: distance, walk time, category affinity, hour fit (A busy while B is quiet), match score |
| perks.csv / referral_rules.csv | 166 / 76 | Margin-safe perks and owner rules (plain text plus parsed JSON) |
| customers.csv | 7,500 | Simulated customers with home lane and how likely they are to act on a prompt |
| transactions.csv | ~562k | Simulated payments (`source` = organic or `padosi_referral`, `pass_id` links a referral visit) |
| next_stop_prompts.csv | ~86k | Every "Next stop?" screen shown, with options, the customer's choice, the matched partner and whether a fallback was used |
| passes.csv | ~14k | One-time passes with `pass_code`, perk, expiry, and redeemed or expired status, linked to the payment that redeemed them |
| weekly_partner_report.csv | ~1.2k | Paid visits, revenue and fees per receiving and sending merchant per week |

**Demo lanes** (about 600 m radius, about 80% enrolled): `bandra_west` (Pali Hill / Hill Road, 70 merchants), `lower_parel` (61), `andheri_lokhandwala` (70).

**Pilot metrics in the data:** 16.5% referral acceptance, 45% pass redemption, about 19 paid visits per enrolled merchant per week.

## Load into PostGIS
```
psql "postgresql://user:pass@localhost:5432/padosi" -f schema.sql -f load.sql
```
`merchants.geom` is a generated `geography(Point)` column with a GiST index, so `ST_DWithin(a.geom, b.geom, 400)` works straight away. An example "open partners nearby, quietest first" query is at the bottom of `load.sql`.

## Rebuild or tweak
```
python -I build_seed.py --zomato <zomato_restaurants_in_India.csv> --upi <upi_transactions_2024.csv> \
  --osm <mumbai_food.json> --profiles profiles/hourly_profiles_external.csv --out seed --seed 42
```
The knobs are at the top of `build_seed.py`: `LANES`, `SKIP_P`, `PAYTM_APP_SHARE`, `FEE_PER_PAID_VISIT_INR` (the ₹ placeholder in the deck), `NEXT_PRIOR` (which category follows which), `PERKS`, `RULE_TEMPLATES`. A run takes about 10 seconds.

## Other folders
- `raw_clean/`: Mumbai-only cleaned extras.
  - Google Maps restaurants with hours, plus 5,000 reviews for LLM prompts.
  - Zomato Mumbai (13.8k merchants, no coordinates).
  - Swiggy Mumbai.
  - BharatPOI (3.5k OSM shops, including pharmacies and supermarkets).
- `profiles/`: hourly shapes from real café, bakery and Indian UPI-store data, ticket sizes, and Sparkov category transitions. Sparkov distances are random, so don't use them for "nearby" logic.
- `llm_eval/owner_rules_hinglish.jsonl`: 50 owner rules in English or Hinglish mapped to the expected rule JSON. It includes cases where the AI should ask a clarifying question or refuse.

## Sources and honesty notes
- **Merchants:** Zomato India via Kaggle (rabhar, 2019 scrape, licence unknown, so demo use only) and OpenStreetMap via Overpass (© OpenStreetMap contributors, ODbL; **show this credit on screen**). Hours were parsed for 2,518 merchants; the rest use category defaults (`hours_source`).
- **Busy hours:** category shapes are blended with UPI Transactions 2024 (Kaggle, CC0, synthetic), NYC coffee-shop POS data and French bakery POS data.
- **Payments, customers, prompts and passes are all simulated.** Present them as a simulation of what Paytm's real transaction data would show.
- **Chai stalls are under-represented.** OSM and Zomato barely list tea stalls, so the lanes have only 0–2 each.

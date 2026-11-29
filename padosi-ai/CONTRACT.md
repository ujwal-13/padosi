# Padosi search service — HTTP contract

Owner: search session (`padosi-ai/search/`). Consumer: agent (`padosi-ai/agent/`).
Base URL: `http://localhost:8001` (override in the agent with `PADOSI_SEARCH_URL`).
All JSON. All times are IST (Asia/Kolkata). `dow` convention in the data: 0 = Monday … 6 = Sunday.

Status: **FINAL v1.3** (2026-11-29). Additive changes only (new optional fields); anything breaking will be written here first.

### Changelog
- **v1.3.2: chips never empty in sparse areas.** `/categories/next` uses three tiers:
  1. Usual next-step categories within `radius_m`.
  2. If there are none, the same categories within 2× the radius (max 1,000 m).
  3. If there are still none, any category except the paid merchant's own.
  - Each chip now carries `radius_m` (pass it to `/search` with that chip) and `off_pattern` (true for tier 3).
  - Example: BKC M00000 at 13:00 has nothing suitable within 500 m, so it gets chai (Chai Point, 660 m), cafe and bakery, all at `radius_m: 1000`.
- **v1.3.1: data enrichment.** Merchant gaps are filled from the dataset's other raw files: Zomato Mumbai and Swiggy are matched by name and only accepted when the area agrees with the merchant's real location, and missing localities come from the nearest merchant (≤ 800 m).
  - Missing localities went from 1,450 to 23. About 70 cuisines, ~120 ratings and ~50 establishments were added.
  - New optional result field `veg` (true / false / null, from Swiggy).
  - `/merchant/{id}` → `merchant.enriched` lists each filled field with its source (e.g. `"locality:nearest_merchant"`).
  - Ranking is unchanged apart from the better data.
- **v1.3: city-wide.** Search now works for **every merchant in Mumbai** (all 4,069), not just the demo lanes. It runs with `PADOSI_CITYWIDE=1`, the default.
  - Every merchant counts as a Padosi network partner, so `enrolled: true` and `enrolled_only` no longer filters anything out. The dataset's real flag is in the new `seed_enrolled` field.
  - Merchants outside the demo lanes get busyness from category curves (`busyness_source: "category_profile"`), partner pairs computed with the seed generator's formula (`pair_source: "computed"`), and a default category perk (`perk_is_default: true`).
  - The score adds next-category affinity and a 0.75 penalty for off-pattern categories.
  - New result fields: `seed_enrolled`, `busyness_source`, `pair_source`, `perk_is_default`. New fields on `paid_merchant`: `seed_enrolled`. New fields on `/merchant/{id}`: `in_network`, `busyness_source`.
- **v1.2.1**: the backend's Mulund demo merchants (Casserts `M90001` + `M90002`–`M90007`, `lane_id: "mulund"`, rules R9001/R9002) are now searchable, mirrored from `backend/src/demoSeed.ts`. The API is unchanged.
- **v1.2** (asked for by the agent): optional `arrive_in_min` on `/search` and `/categories/next`. It adds `arrival_at`, `open_on_arrival`, `busyness_on_arrival` and `closes_in_min` per result, and makes `open_only`, the receiver's `accept_hours` and `fit_now` arrival-aware. When it is 0 or absent, nothing changes.
- **v1.1** (asked for by the pitch-deck flow):
  - `category` chip filter (string or list).
  - `enrolled_only` now **defaults to true**, so only Padosi network partners are returned.
  - `exclude_merchant_ids` for the closed or sold-out fallback.
  - Every `rule_json` key is enforced, and unknown keys are reported.
  - The blended score is led by live busy/quiet fit (`fit_now`). `hour_fit` and `busyness_now` are returned per result, and `paid_merchant.busyness_now` is new.
  - New endpoint `GET /categories/next` for the chips.
- v1: initial.

---

## `GET /health`
```json
{"status": "ok", "qdrant": "ok", "qdrant_host": "7627587f-....us-west-1-0.aws.cloud.qdrant.io", "collection": "padosi_merchants", "points": 4062, "embedder": "fastembed:BAAI/bge-small-en-v1.5"}
```
`status` is `"degraded"` if Qdrant is unreachable or the collection is empty. `qdrant_host` is `localhost` for local Docker and the cluster host for Qdrant Cloud.

---

## `POST /search`
Find next-stop candidates near the customer, right after they paid at `paid_merchant_id`.

### Request
| field | type | default | notes |
|---|---|---|---|
| `lat` | float | — | customer latitude. Required unless `paid_merchant_id` is given (then the paid merchant's coordinates are used). |
| `lon` | float | — | customer longitude. Same rule as `lat`. |
| `paid_merchant_id` | string? | null | merchant the customer just paid at, e.g. `"M00096"`. Excluded from results; its referral rules + partner pairs are applied. |
| `query` | string? | `""` | free text ("something sweet", "quiet cafe to work", "cheap chai"). If non-empty, ranking is semantic-first. |
| `radius_m` | int? | 500 | geo radius (max 2000). |
| `top_k` | int? | 10 | max results (max 50). |
| `at` | string? | now (IST) | ISO8601 datetime. Naive values are treated as IST. Drives `open_now`, `busyness_now`, rule hours. |
| `category` | string \| string[]? | null | the chip the customer picked (`"dessert"` or `["dessert","chai"]`). One of `restaurant, quick_bites, cafe, chai, dessert, bakery, bar, beverages`. Uses the Qdrant keyword index on `category`. |
| `categories` | string[]? | null | old alias of `category` (still accepted; the two are merged). |
| `enrolled_only` | bool? | **true** | only Padosi network merchants (the ones that can honour a perk or pass). Set `false` to see everything. |
| `exclude_merchant_ids` | string[]? | `[]` | extra merchants to leave out, e.g. the partner that turned out closed or sold out (fallback). |
| `arrive_in_min` | int? | 0 | v1.2. Extra minutes before the customer sets off (0..240). When > 0, each hit is evaluated at **arrival = `at` + walk_min + arrive_in_min**; see the arrival fields below. |
| `open_only` | bool? | true | drop merchants that are closed at `at`. Closed merchants never come back unless this is `false`. Merchants without hours data count as closed when it is true. |

Example: lunch rush, Monday 13:00, the customer tapped the **Dessert** chip.
```json
{
  "lat": 19.0604,
  "lon": 72.8294,
  "paid_merchant_id": "M00096",
  "query": "",
  "category": "dessert",
  "exclude_merchant_ids": [],
  "radius_m": 500,
  "top_k": 5,
  "at": "2026-11-30T13:00:00+05:30"
}
```

### Response
Real response (trimmed to 2 results) for the request above:
```json
{
  "results": [
    {
      "merchant_id": "M03354",
      "name": "Bombay Sweet Shop",
      "category": "dessert",
      "cuisines": null,
      "locality": null,
      "lat": 19.059474,
      "lon": 72.8290595,
      "distance_m": 109.0,
      "walk_min": 1.5,
      "rating": null,
      "avg_ticket_inr": 160,
      "enrolled": true,
      "open_now": true,
      "busyness_now": 0.142,
      "perk_text": "Free waffle cone upgrade",
      "match_score": 0.683,
      "category_affinity": 0.45,
      "hour_fit": 0.224,
      "is_partner": true,
      "fit_now": 0.858,
      "semantic": null,
      "score": 0.7428
    },
    {
      "merchant_id": "M03044",
      "name": "Birdy's Bakery & Patisserie",
      "category": "dessert",
      "cuisines": null,
      "locality": null,
      "lat": 19.0602798,
      "lon": 72.8296773,
      "distance_m": 32.1,
      "walk_min": 0.4,
      "rating": null,
      "avg_ticket_inr": 160,
      "enrolled": true,
      "open_now": true,
      "busyness_now": 0.285,
      "perk_text": "Free waffle cone upgrade",
      "match_score": 0.7326,
      "category_affinity": 0.45,
      "hour_fit": 0.2029,
      "is_partner": true,
      "fit_now": 0.715,
      "semantic": null,
      "score": 0.7385
    }
  ],
  "rules_applied": [],
  "paid_merchant": {
    "merchant_id": "M00096",
    "name": "The Bandra Project by PizzaExpress",
    "category": "restaurant",
    "cuisines": "Italian, Pizza",
    "locality": "Pali Hill, Bandra West",
    "lat": 19.060348036300002,
    "lon": 72.8294450417,
    "lane_id": "bandra_west",
    "enrolled": true,
    "rating": 4.3,
    "avg_ticket_inr": 1100,
    "busyness_now": 1.0,
    "referral_rules": []
  },
  "at": "2026-11-30T13:00:00+05:30",
  "referrals_paused": false
}
```

`rules_applied` examples from other bandra_west paid merchants:
```json
["paid merchant rule R0020: \"Don't send people to other restaurants\" -> blocked restaurant"]
["paid merchant rule R0020: \"Don't send people to other restaurants\" -> blocked restaurant", "no category left after rules (requested: restaurant)"]
["excluded on request: M03354"]
["paid merchant rule R0033: \"Dusre restaurant ko customer mat bhejo, sirf dessert aur chai\" -> only dessert, chai"]
["paid merchant rule R0061: \"Only send customers to places within 300 metres\" -> radius 500 m -> 300 m"]
["paid merchant rule R0028: \"Only refer to places open after 11 PM\" -> removed 41 not open at 23:00"]
["receiver rule R0040 (M01987 Celejor): accepts visitors only in its hours -> removed"]
["paid merchant rule R0012: \"No referrals after 9 PM\" -> referrals only 00:00-21:00; paused at 22:30"]
```
Note: `cuisines`, `locality`, `rating` can be `null` (OSM-only merchants).

Field notes:
- `distance_m`: haversine from the request `lat/lon`. `walk_min` = distance / 75 m/min (≈4.5 km/h), rounded to 0.1.
- `busyness_now`: 0..1 (1 = that merchant's busiest hour). Since v1.3 it is set for every merchant. `busyness_source` says where it comes from:
  - `"seed"`: the merchant's own curve (demo-lane and Mulund merchants).
  - `"category_profile"`: the average curve of its category, everywhere else.
- `enrolled` (v1.3): in the Padosi network. In city-wide mode this is always `true`. `seed_enrolled` is the dataset's original flag (true only for about 80% of demo-lane merchants).
- `pair_source`: `"seed"` (precomputed in `partner_pairs.csv`), `"computed"` (same formula, computed on the fly for any two merchants within 500 m), or `null`.
- `perk_is_default`: `true` when `perk_text` is the default perk for the category (from `PERKS` in `build_seed.py`) and not a merchant-specific seed perk. Backend pass issuing may not know these perks.
- `perk_text`: perk the merchant offers to Padosi visitors, `null` if none.
- `match_score`, `category_affinity`, `hour_fit`: from the precomputed partner pair (paid_merchant → hit); `null` when that pair does not exist. `is_partner` = pair exists. `hour_fit` is the pair's typical busy/quiet complementarity across the day.
- Arrival fields (v1.2). They are always present; when `arrive_in_min` is 0 they describe arrival after just the walk:
  - `arrival_at`: ISO8601 IST arrival time.
  - `open_on_arrival`: bool, or `null` if there is no hours data.
  - `busyness_on_arrival`: 0..1 from the same hourly table at the arrival hour; `null` outside the demo lanes.
  - `closes_in_min`: minutes from arrival until the current open interval ends (past-midnight intervals handled); `null` if not open on arrival or unknown.
  - When `arrive_in_min` > 0:
    - `open_only=true` also drops hits not open on arrival (`rules_applied`: `"open_only: removed N closed on arrival (+X min)"`).
    - The receiver's `accept_hours` is checked at arrival.
    - `fit_now` uses `busyness_on_arrival` for the partner; the origin stays at `at`.
- `fit_now`: live busy/quiet fit (0..1) = `paid_merchant.busyness_now × (1 − busyness_now)`, which is high when the origin is busy now and the partner is quiet now. When either busyness is unknown it falls back to `hour_fit`, then to `0.5·(1 − busyness_now)`, then to 0.25.
- `semantic`: cosine similarity to `query` (0..1); `null` when no query.
- `score`: 0..1, higher = better. Results are sorted by `score` desc.
  - no query (v1.3): blended = **0.30·fit_now** + 0.05·hour_fit + 0.15·affinity + 0.10·min(match_score,1) + 0.20·closeness + 0.10·rating/5 + 0.05·enrolled + 0.05·open.
    - closeness = 1 − distance/radius.
    - affinity = category_affinity/0.45, capped at 1.
    - Missing values: hour_fit → fit_now, match_score → 0.25, affinity → 0.5, rating → 3.5.
    - Then × 0.75 when `category_affinity == 0`, i.e. the hit's category is not a plausible next step after the paid merchant's (e.g. restaurant → bar or restaurant → restaurant).
    - Busy/quiet fit (fit_now + hour_fit) is still the largest share at 35%.
  - with query: `0.65·semantic + 0.35·blended`.
- `rules_applied`: human-readable strings, safe to show/quote to the LLM. Empty list if nothing applied.
- `paid_merchant`: `null` if no `paid_merchant_id`. Includes `busyness_now` (origin's 0..1 busyness at `at`, `null` outside demo lanes).
- `referrals_paused`: `true` when the paid merchant's `active_hours` rule says no referrals at `at`. Then `results` is `[]` and `rules_applied` says why.

Rules enforced (from `referral_rules.rule_json`). These are every distinct key in `referral_rules.csv`, plus `blocked_hours` from `build_seed.py`. Each one that fires is listed in `rules_applied`:
| key | whose | effect |
|---|---|---|
| `block_categories` | paid merchant | hits in these categories removed ("block rivals") |
| `allow_categories` | paid merchant | only these categories kept |
| `max_distance_m` | paid merchant | radius shrunk to this |
| `partner_open_after` | paid merchant | hit must be open at that hour (`23` = 11 PM) on that day |
| `active_hours` `[s,e)` | paid merchant | outside it → `referrals_paused: true`, no results |
| `blocked_hours` `[s,e)` | paid merchant | inside it → `referrals_paused: true`, no results |
| `accept_hours` `[s,e)` | receiving merchant (each hit) | hit removed if the customer would arrive outside it |
Unknown keys are not enforced; they are reported as `"... unknown rule key X ignored"`. The paid merchant's rules apply even if the request asks for a category the rules block (the result is then empty, and `rules_applied` says why).

Errors: `404 {"detail": "unknown merchant M99999"}`; `422` for bad input (FastAPI validation shape).

---

## `GET /merchant/{merchant_id}`
```json
{
  "merchant": {"merchant_id": "M00096", "name": "The Bandra Project by PizzaExpress", "establishment": "Casual Dining", "category": "restaurant", "cuisines": "Italian, Pizza",
               "lat": 19.06, "lon": 72.83, "locality": "Bandra West", "address": "...", "rating": 4.1, "votes": 512,
               "avg_cost_for_two": 700, "price_range": 2, "avg_ticket_inr": 350, "lane_id": "bandra_west",
               "enrolled": true, "hours_text": "9 AM to 11 PM", "hours_source": "parsed"},
  "hours": [{"dow": 0, "open_min": 540, "close_min": 1380}],
  "perks": [{"perk_id": "P0001", "perk_text": "Free mocktail upgrade", "est_cost_inr": 40, "cost_share_of_ticket": 0.033}],
  "referral_rules": [{"rule_id": "R0007", "rule_text": "...", "rule_json": {"block_categories": ["dessert"]}}],
  "open_now": true
}
```
404 if unknown.

---

## `GET /categories/next?merchant_id=M00096&at=2026-11-29T13:00:00%2B05:30`
Chips for the "Next stop?" screen. `at` is optional (default now IST). Optional `lat`, `lon`, `radius_m` (default 500).
The ranking comes from the seed generator's category-transition prior (`NEXT_PRIOR` in `build_seed.py`; `profiles/category_transitions.csv` uses Sparkov categories that don't map to ours). It keeps only categories that have at least one eligible merchant **right now**, using the same rules and filters as `/search` with `enrolled_only=true` and `open_only=true`. It returns at most 3, best first.
```json
{
  "merchant_id": "M00096",
  "category": "restaurant",
  "at": "2026-11-30T13:00:00+05:30",
  "referrals_paused": false,
  "options": [
    {
      "category": "dessert",
      "label": "Dessert",
      "prior": 0.45,
      "candidates": 6,
      "top_pick": {
        "merchant_id": "M03354",
        "name": "Bombay Sweet Shop",
        "distance_m": 105.3,
        "perk_text": "Free waffle cone upgrade",
        "score": 0.7443
      }
    },
    {
      "category": "chai",
      "label": "Chai",
      "prior": 0.2,
      "candidates": 2,
      "top_pick": {
        "merchant_id": "M02784",
        "name": "Chaayos",
        "distance_m": 109.3,
        "perk_text": "Free bun maska with 2 chais",
        "score": 0.6735
      }
    },
    {
      "category": "cafe",
      "label": "Cafe",
      "prior": 0.2,
      "candidates": 9,
      "top_pick": {
        "merchant_id": "M03842",
        "name": "indulge creamery",
        "distance_m": 29.5,
        "perk_text": "Priority pickup",
        "score": 0.6907
      }
    }
  ],
  "rules_applied": []
}
```
Optional `arrive_in_min` (v1.2) is passed through to the underlying search, so chips only count merchants open on arrival, and `top_pick` also carries `open_on_arrival`, `busyness_on_arrival` and `closes_in_min`.
`options` is `[]` when referrals are paused or nothing eligible is open. The app always adds its own "Skip" chip. Picking a chip → `POST /search` with `category` set to it. 404 for an unknown merchant.

---

## `GET /tool-schema`
Returns an OpenAI function-calling tool definition (`{"type": "function", "function": {"name": "search_nearby", "description": ..., "parameters": {JSON Schema}}}`) whose parameters are exactly the `/search` request body. The agent can pass it straight into `tools=[...]` and forward the call's arguments as the `POST /search` body.

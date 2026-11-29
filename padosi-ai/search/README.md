# Padosi search service

The "Next stop?" search tool. It takes the customer's location and the merchant they just paid at, and returns open, nearby
partner merchants. Retrieval uses Qdrant (geo_radius filter, plus vector search when a query is given). Hits are enriched
from the seed data and ranked by a blended score. The HTTP contract is in [`../CONTRACT.md`](../CONTRACT.md).

## Run (Windows PowerShell, from `padosi-ai/search`)
```powershell
pip install -r requirements.txt
docker compose up -d                 # Qdrant on :6333 (dashboard: http://localhost:6333/dashboard)
python ingest.py                     # 4,062 points; ~5 min on CPU with local fastembed
python -m uvicorn app:app --port 8001
python smoke_test.py                 # in another terminal
```
- **Embeddings:** if `EMBED_API_KEY` is empty, the service uses local `fastembed` (`BAAI/bge-small-en-v1.5`, 384-d, which downloads once and then works offline). To use a hosted model, set `EMBED_BASE_URL`, `EMBED_API_KEY` and `EMBED_MODEL` (OpenAI-compatible `/embeddings`) and **re-run `ingest.py`**. The service and the ingest must use the same embedder, and `/health` warns when they differ.
- **Qdrant Cloud (current setup):** `search/.env` sets `QDRANT_URL` to the team cluster and `QDRANT_API_KEY_FILE=../../hackathon_api_key.txt` (the key stays in that file, so don't commit or share it). The cluster is already ingested, so you can skip `docker compose` and `ingest.py`. To go back to local Docker, delete those two lines in `.env`. `/health` shows `qdrant_host`. There is also a no-Docker fallback that uses embedded local mode: `QDRANT_URL=` and `QDRANT_PATH=./qdrant_local` (single process, so ingest first and then serve).
- See `.env.example` for all settings.

## Files
| file | what |
|---|---|
| `docker-compose.yml` | Qdrant 1.12 with a persistent volume |
| `ingest.py` | Builds embedding text from name, category, establishment, cuisines, locality, price, rating, perk, and up to 2 gmaps review snippets (matched by name and locality; 109 merchants). Payload = all merchant fields + `location{lat,lon}` (geo index) + keyword indexes `category`, `lane_id`, `merchant_id` + bool index `enrolled`. `lane_id` is `"none"` for non-lane merchants. `--dry-run` prints sample texts. |
| `engine.py` | `search_nearby(...)` and `merchant_detail(...)` |
| `data.py` | Seed CSVs held in memory: hours (with past-midnight handling), busyness, partner pairs, perks, rules |
| `app.py` | FastAPI: `POST /search`, `GET /categories/next`, `GET /merchant/{id}`, `GET /health`, `GET /tool-schema` |
| `smoke_test.py` | End-to-end checks with paid merchant `M00096` (The Bandra Project by PizzaExpress, bandra_west) |

## How a search works
1. Paid merchant's rules. `active_hours`/`blocked_hours` can pause referrals (`referrals_paused: true`, no results). `max_distance_m` shrinks the radius. `allow_categories`/`block_categories`, the `category` chip and `enrolled_only` (default true) become Qdrant filters. Unknown rule keys are reported.
2. Qdrant runs `geo_radius(lat, lon, radius)` and excludes the paid merchant plus `exclude_merchant_ids` (the closed or sold-out fallback). With a query, it does a vector search within that filter; without one, it scrolls every point in the circle.
3. Each hit gets: haversine `distance_m`, `walk_min` (75 m/min), `open_now` (from `merchant_hours` at `at`, IST, dow 0 = Mon), `busyness_now` (weekday/weekend curve), `perk_text`, and `match_score`/`category_affinity`/`hour_fit` from `partner_pairs` (paid → hit).
4. Hit-level rules. Closed merchants are dropped (`open_only`). The paid merchant's `partner_open_after` requires the hit to be open at that hour. The receiver's `accept_hours` is checked at arrival time.
5. Score. `fit_now` = origin busyness now × (1 − partner busyness now), i.e. the busy/quiet pairing. Blended = 0.30·fit_now + 0.05·hour_fit + 0.15·next-category affinity + 0.10·match + 0.20·closeness + 0.10·rating + 0.05·enrolled + 0.05·open, then × 0.75 for categories that are not a plausible next step. With a query: 0.65·semantic + 0.35·blended.
6. `GET /categories/next` ranks next categories by the seed's `NEXT_PRIOR` and keeps the top 3 that have at least one eligible merchant right now (drives the Dessert / Chai / Skip chips).

Every rule that removed or changed something is listed in `rules_applied` as human-readable text.

## Data enrichment (`enrich.py`, runs at startup and in ingest)
Qdrant only holds the merchants, because that is what gets searched. Everything else in the dataset is joined per result from memory (`data.py`): hours, busyness, partner pairs, perks and rules. `enrich.py` also fills gaps in `merchants.csv` from `raw_clean/`:
- **Zomato Mumbai (13.8k rows) and Swiggy (1.3k):** joined by name. A match is accepted only when the row's area agrees with the merchant's own locality, or with the locality of its nearest neighbour within 1.5 km. This rejects chains and same-name shops.
  - Fills cuisines, rating and establishment, plus Swiggy's `veg` flag.
- **Locality:** if still missing, it comes from the nearest merchant that has one (≤ 800 m).
- **Results:** missing localities went from 1,450 to 23. Existing values are never overwritten, and provenance is in `merchant.enriched`.
- **Not used in search, on purpose:**
  - `transactions`, `next_stop_prompts`, `passes` and `customers` are the simulated ledger. The backend (Postgres) and the agent (customer history) use them. Using them for ranking would leak the agent eval's answer key.
  - `bharatpoi_mumbai.csv` is non-food POIs (pharmacies, banks).

## Run as a script
`powershell -ExecutionPolicy Bypass -File padosi-ai\search\start.ps1` starts on Qdrant Cloud. `-Local` uses Docker Qdrant, and `-Ingest` re-ingests first. Startup warms up the embedder and Qdrant, so there is no cold first request.

## Accuracy audit
`python audit_invariants.py` sends 300 randomized `/search` calls: every merchant that has a rule, 60 lane merchants and 162 city-wide ones, at random times, with chips and arrival. It independently re-checks every result against the seed data: radius, open now and on arrival, block/allow categories, max distance, partner_open_after, accept_hours, pauses, exclusions, sorting and distance. Last run: 0 violations (`evidence/audit_invariants.txt`).

## City-wide mode (default, `PADOSI_CITYWIDE=1`)
The seed only has busyness, partner pairs, perks and enrollment for the ~200 demo-lane merchants. City-wide mode makes every one of the 4,069 merchants work, with no re-ingest needed (it is all computed in `data.py` at startup):
- **Network:** every merchant counts as a Padosi partner (`enrolled: true`). The dataset's flag is kept as `seed_enrolled`.
- **Busyness:** merchants without a curve get their category's mean lane curve (`busyness_source: "category_profile"`).
- **Partner pairs:** pairs not in `partner_pairs.csv` are computed on demand with `build_seed.py`'s formula: 0.35·affinity/0.5 + 0.35·hour_fit/0.5 + 0.30·exp(−d/300), where hour_fit = mean(A busy at h × B quiet at h+1). These are marked `pair_source: "computed"`.
- **Perks:** merchants without a perk get the first perk for their category from `PERKS` in `build_seed.py` (`perk_is_default: true`).

`PADOSI_CITYWIDE=0` restores the lane-only behaviour.

## Mulund demo merchants (from the backend)
`demo_mulund.py` mirrors the backend's invented Mulund demo shops (`backend/src/demoSeed.ts`): Casserts `M90001` plus `M90002`–`M90007`. It carries the same coordinates, hours, busyness, perks, rules (R9001 "no other dessert shops", R9002 "within 300 m") and partner pairs. They load into the seed layer automatically (turn off with `PADOSI_DEMO_MULUND=0`). To push them into an existing collection without a full re-ingest, run `python ingest.py --only demo`. If `demoSeed.ts` changes, update `demo_mulund.py` and re-run that.

## Good demo merchants (bandra_west)
| id | name | rule |
|---|---|---|
| M00096 | The Bandra Project by PizzaExpress | none (clean baseline) |
| M00417 | Candies (cafe) | "No referrals after 9 PM" → paused at 22:30 |
| M00748 | Pali Village Cafe | "Don't send people to other restaurants" |
| M01506 | Eat Around the Corner | Hinglish: "sirf dessert aur chai" |
| M00945 | The Irish House (bar) | "Only refer to places open after 11 PM" |
| M03047 | Tibb's Frankie | "within 300 metres" |

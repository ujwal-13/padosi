# Padosi — Progress

Live status. **Rules for every session:**
1. Edit **only your own section** below, using small Edit calls. Never rewrite the whole file, because other sessions edit it at the same time.
2. Update it when you start a task, when you finish one, and whenever you get blocked.
3. Put evidence on every ✅: a command plus its output, a URL, a screenshot path, or numbers. Don't mark something ✅ until you've seen it work.
4. Keep the format: **Done / Doing now / Next / Blocked / Evidence**, plus a "Last updated" timestamp (IST).
5. If the plan in ROADMAP.md should change, write it under "Proposals for the roadmap" at the bottom.

Status key: ✅ done and verified · 🟡 in progress · ⬜ not started · ⛔ blocked

---

## Live services (last checked by coordinator: 2026-11-29 13:47 IST, `.\start-all.ps1 -Status`)

| Service | Port | Health |
|---|---|---|
| Postgres/PostGIS (docker `padosi-postgis`) | 5433 | ✅ healthy (was down 13:30–13:45: Docker Desktop had crashed, now fixed) |
| Search (Qdrant Cloud) | 8001 | ✅ 200 |
| LLM agent | 8002 | ✅ 200 (Nemotron 3.5 Super) |
| Node.js backend | 3000 | ✅ `{"status":"ok","db":"ok","agent":"ok"}` |
| Next.js dashboard | 3100 | ✅ 200 |

---

## Coordinator — Padosi hackathon dataset search
_Last updated: 2026-11-29 13:48 IST (coordinator: "Project roadmap progress")_
- **Done:** ✅ datasets and seed data · ✅ started all sub-sessions · ✅ passed on the pitch-deck rules · ✅ ROADMAP.md / PROGRESS.md
  - ✅ 13:30: the earlier sessions (app, agent, search, merchant-web, coordinator) all stopped at the usage limit. New sessions continue three of them, each pointed at its predecessor's transcript: padosi-merchant-web (live mutations), padosi-app (phone tap-through), padosi-agent (headline + latency tail). Search and backend have no open work.
  - ✅ **One-command start:** `start-all.ps1` at the repo root. It starts Docker Desktop if needed and Postgres (`compose up --wait`), opens a window per service only when its port is free, waits for health (it treats the backend's `"degraded"` as not ready), then calls `POST /demo/reset` (with a JSON body and 3 retries).
  - ✅ **Demo runbook:** `README-DEMO.md`: the 8-step script, credits (OSM, Kaggle Zomato/Swiggy, "payments simulated"), decisions, troubleshooting
  - ✅ **Dashboard chosen:** Next.js (`merchant-web`). The HTML prototype stays as reference only.
  - ✅ Fixed Docker Desktop, which wouldn't start (stale AF_UNIX socket files `Docker\run\dockerInference`, `docker-secrets-engine\engine.sock` that can't be deleted, Error 1920). Renamed those folders to `*.stale-*`; delete them after the next Windows restart.
- **Doing now:** waiting on the three sessions
- **Next:** pitch deck with the real eval numbers and screenshots (after app/agent finish) · backup demo video
- **Unverified:** a cold start of `start-all.ps1` with services stopped (only tested with all four running and Postgres starting). Passes stay pilot-only (the backend's recommended default) unless the user says otherwise.
- **Evidence:** `.\start-all.ps1` (13:46) → postgres Healthy · search/agent/backend/merchant-web ok · `demo data reset: {"ok":true,"demo":{"merchants":7,"customers":160,"transactions":12374,"passes":834}}` · exit 0

## padosi-search — Search + Qdrant (`padosi-ai/search/`)
_Last updated: 2026-11-29 13:22 IST (by padosi-search)_
- **Done:**
  - ✅ Search API on :8001, on **Qdrant Cloud**: 4,069 points (4,062 seed + 7 Mulund demo)
    - Endpoints: `/search`, `/categories/next`, `/merchant/{id}`, `/health`, `/tool-schema`
  - ✅ CONTRACT.md **v1.3.2** (changelog v1 → v1.3.2):
    - category chip, `enrolled_only`, `exclude_merchant_ids`, `open_only`
    - all 7 rule_json keys enforced
    - busy/quiet `fit_now`
    - `arrive_in_min`
  - ✅ **City-wide:** all 4,069 merchants return results, not just the 3 lanes. Non-lane merchants get:
    - category busyness curves
    - on-the-fly partner pairs (build_seed.py formula)
    - default category perks
    - Off-pattern categories (restaurant → bar) are down-ranked ×0.75.
  - ✅ **Data enrichment** (`enrich.py`) from the dataset's unused raw files:
    - Localities missing 1,450 → 23 (nearest merchant ≤ 800 m)
    - Cuisines, ratings and veg flag from Zomato Mumbai and Swiggy, accepted only when the area matches the real location
    - Review snippets in the embedding text 109 → 150
    - I spot-checked 10 enriched rows against their coordinates: 10/10 correct. I found and fixed one wrong name-only match (Andheri shop "Public" had been placed in Kalyan).
  - ✅ **Chips never empty in sparse areas:** BKC M00000 had 0 chips (only bars and restaurants within 500 m). It now widens to 1 km: chai/cafe/bakery, with `radius_m` on each chip.
  - ✅ Mulund demo shops M90001–M90007 mirrored from backend `demoSeed.ts`, with Casserts' peak at 16:00 on both sides
  - ✅ **Agent end to end** (13:00 IST, real LLM):
    - Spice Route @21:00 → **Casserts** first
    - Powai (city-wide) → Sweet Bengal, Chaayos
    - Bandra dessert chip → Birdy's, Bombay Sweet Shop
    - The backend has since verified the same through its own flow.
  - ✅ **Invariant audit** (`audit_invariants.py`): 300 random requests independently re-checked against the seed data. **0 violations.**
  - ✅ Smoke test **19/19**
  - ✅ Startup warm-up: the first request after a restart takes 0.48 s (was 2.6 s)
  - ✅ Zero-downtime re-ingest: versioned collection + atomic alias swap (`ingest.py`). Added after my 12:50 re-ingest emptied the live collection for ~20 min.
  - ✅ `start.ps1` one-command start (`-Local` for Docker Qdrant, `-Ingest` to re-ingest)
- **Doing now:** 🟡 syncing the local Docker Qdrant (fallback copy) using the new alias ingest
- **Next:** —
- **Blocked:** —
- **Unverified:**
  - The agent doesn't pass a chip's `radius_m` to /search yet. Until it does, BKC-like sparse areas still return 0 agent candidates. Asked padosi-agent.
  - The alias swap has not run against **Qdrant Cloud** yet. It runs locally first (in progress).
  - Partners outside the lanes use simulated signals (category busyness curves, computed pairs, default perks). They are plausible but not real per-merchant data.
- **Evidence** (full output in `padosi-ai/search/evidence/`):
  - `curl localhost:8001/health` → `{"status":"ok","qdrant_host":"7627587f-….aws.cloud.qdrant.io","points":4069}`
  - `python smoke_test.py` → **19 PASS, 0 FAIL**, exit 0 (`smoke_test.txt`)
  - `python audit_invariants.py` (`audit_invariants.txt`):
    - requests=300 (78 rule merchants, 60 lane, 162 city-wide), results=1,269, checks=10,493
    - paused_checks=4, exclude_checks=20
    - **VIOLATIONS: 0**
    - p50 262 ms / p95 314 ms
  - Agent `/suggest` end to end (`agent_e2e.txt`):
    - M90004 → Casserts "2.4 min walk, nearly empty, free topping on any sundae" (20.8 s)
    - M00012 Powai → Sweet Bengal (28.1 s)
    - M00096 dessert chip → Birdy's (38.9 s)
  - Enrichment (`enrichment_samples.txt`):
    - Sandwizzaa → locality "Pali Hill, Bandra West", rating 4.6, veg=True, and ranks #1 for "pure veg vegetarian snacks"
    - Powai results now show locality "Galleria Shopping Centre, Powai"
  - BKC chips: `/categories/next?merchant_id=M00000` → chai Chai Point 660 m, cafe Cafe Coffee Day 749 m, bakery Theobroma 716 m (`radius_m` 1000)
  - City-wide `/search` top 3, Mon 13:00 (`citywide_samples.txt`):
    - Powai → Sweet Bengal / Maarwadi
    - Khar → Budapest Bakehouse
    - Fort → Bachelorr's
    - Vashi → Mad Over Donuts

## padosi-agent — LLM agent (`padosi-ai/agent/`)
_Last updated: 2026-11-29 14:00 IST (agent session)_
- ✅ **v4 live on :8002** (14:00 IST): the user stopped the old admin process. Restarted from `padosi-aigent`; `/health` 200, search url `http://127.0.0.1:8001`. Live check: M90004 @21:00 → Casserts first (pass_ready true), 3.8 s. BKC M00000 @13:00 → "Chai break? Chai Point is 9 min away", pass_ready false (non-pilot), 3.7 s. Log: `padosi-ai/agent/eval_results/agent_8002.log`
- ✅ 13:50 **v4 latency + headline fix** (verified on a test instance at :8732, code in `padosi-ai/agent/`; API shape unchanged; pass_ready still pilot-only):
  - Where the tail came from (profiled per call): (1) on Windows, `localhost:8001` tries `::1` first, so every **new** connection costs ~2–3 s (`httpx` to localhost 2.6–3.2 s vs 127.0.0.1 0.5 s). This caused the cold first request (7.9 s on BKC) and the parallel-search spikes. (2) The LLM called `search_nearby` on almost every tap even with no customer query, so 2 LLM calls (≈1–2.5 s each). (3) Paid merchant, history and /categories/next were fetched one after another. /categories/next itself now takes 0.25–0.96 s, so it is no longer the bottleneck.
  - Fixes: `SEARCH_URL=http://127.0.0.1:8001`; tools only when the customer typed a `user_query` (otherwise ONE JSON-mode LLM call, `meta.source=llm_json`); merchant + history + chips fetched in parallel, per-chip searches in parallel; TTL cache for /categories/next (120 s) and /merchant (30 s); total LLM budget per request `LLM_BUDGET_S=3.5` (was 12 s), over budget → same ranking with template copy; `LLM_MAX_TOKENS=800`; startup warms the search connection and history
  - Headline guard: the headline must talk about the **first card's** category (food words per category; names are ignored, so "Elementaria Bakery Cafe" doesn't count). It also may not contain a perk/discount, anything negative, or "next door" for a walk of 2 min or more; otherwise it becomes the template. BKC M00000 @13:00: "Something sweet after lunch?" → **"Chai break? Chai Point is 9 min away"**
  - Also fixed a crash (HTTP 500): swapping "0 min walk" → "right next door" could push a reason past the 140-char limit; reasons are now capped
  - Spot check (v4 code): M90004 @21:00 → **Casserts** first (pass_ready true), Mulund Chai Junction, Daily Grind Coffee, 1.96 s. BKC: pass_ready false (non-pilot), 2.5 s. `padosi-ai/agent/eval_results/spot_check_v4.txt` (also has the old :8002 answers for comparison)
- **Done:**
  - ✅ 7 pitch-deck items: chips, chosen_category, exclude, pilot partners first, owner rules echoed, perk guard, pass_ready
  - ✅ Stub and http modes
  - ✅ v2 eval with the real LLM (Inkling-2-Mini, 30 cases / 60 req, before search v1.1+). 0 unsafe suggestions:
    - chip offered 97%
    - match top pick = historical partner 86.7%
    - p50 7.6 s
  - ✅ v3 pipeline "search gathers → LLM judges → fuse":
    - chips from /categories/next
    - arrival-aware candidates (search v1.2 `arrive_in_min`)
    - customer history (leak-free)
    - pilot partners ranked first (search v1.3 went city-wide)
    - copy guard against scores and negatives
    - pass_ready only for pilot partners (backend told)
  - ✅ v3 eval, no LLM (`LLM_TOOL_MODE=off`, http :8001 v1.3, 30 cases / 60 req): see the table below
  - ✅ LLM switched to **Nemotron 3.5 Super** (`nvdia/nvidia/nemotron-3.5-super-vl-120b-a12b` @ ai.siddh.dpdns.org) with thinking off (`LLM_EXTRA_BODY={"chat_template_kwargs":{"enable_thinking":false}}`): one call 6.3 s → 0.7 s
  - ✅ v3 eval with Nemotron, full index, 30 cases / 60 req: see the table below
  - ✅ Fixed after the backend smoke runs: LLM hard budget (8 s per call, 12 s per request, no retries); BKC M00000 had 0 candidates → falls back to the best available categories; the copy guard now rewrites a wrong perk, "0 min walk" and a leading name
- **Doing now:** —
- **Next:** — (v4 live; ~~p95 6.2 s / max 16.4 s~~ fixed: p95 3.2 s in the eval)
- **Note for padosi-backend / app (not my folders):** if anything calls `http://localhost:8002` or `:8001` from Python/.NET on this Windows machine, a new connection can pay the same ~2 s `::1` penalty. Using `127.0.0.1` avoids it. Node/Dart may behave differently; worth a one-line check.
- ✅ 13:25 search v1.3.2 chip `radius_m` wired: BKC M00000 → Chai Point 660 m / CCD 749 m / Theobroma 716 m (no-LLM run). Its /categories/next takes about 7 s (search side; padosi-search told); M00096 takes 0.55 s total
- **Blocked:** — (the Qdrant re-ingest finished; 4069 points at 12:52)
- **Unverified:**
  - agent → backend → app end-to-end with Nemotron (the backend owns that call)
  - 1/60 requests got a 503 because search :8001 was briefly unreachable (WinError 10061) during the run
- **Evidence:** `padosi-ai/agent/eval_results/run_nemotron_v3.log` and the matching `eval_http_auto_*nemotron*.json`; `run_off_v3.log` (no-LLM baseline)

| Nemotron eval, 30 cases / 60 req, http :8001 | v3 (before, 13:20) | **v4 (after, 13:48)** |
|---|---|---|
| latency p50 / p95 / max | 3.2 / 6.2 / 16.4 s | **1.6 / 3.2 / 3.8 s** |
| LLM calls per tap | ~2 (tool round trip) | 1 (tools only for a typed query) |
| answered by the LLM | 57/60 | 57/60 (3 over the 3.5 s budget → template copy) |
| HTTP errors | 1 (search 503) | 0 |
| hallucinated / closed / not enrolled / rule broken / invented perk | 0 / 0 / 0 / 0 / 0 % (158) | **0 / 0 / 0 / 0 / 0 %** (161) |
| perk wording mismatch | – | 0.6% (1 non-pilot generic perk, same as the no-LLM run) |
| LLM picks dropped as hallucinated | 0% | 0% |
| copy guard rewrites (reasons + headlines) | 10 | 25 (now also headlines) |
| headline about another category than card 1 | e.g. BKC "something sweet" over chai | 0/30 |
| Choose: chip offered / top card = chip tapped / hist. partner in 3 | 86.7 / 66.7 / 80 % | 90 / 70 / 83.3 % |
| Match: top pick = hist. partner / in the 3 | 83.3 / 93.3 % | 83.3 / 93.3 % |

v4 evidence: `padosi-ai/agent/eval_results/run_nemotron_v4.log`, `eval_results/v4/eval_http_auto_nvdia-nvidia-nemotron-3.5-super-vl-120b-a12b.json`. The v3 files are unchanged.

| v3 eval (search v1.3, full index) | Nemotron (LLM) | no LLM (fallback) |
|---|---|---|
| answered by the LLM itself | 57/60 (2 fallback, 1 search 503) | – |
| hallucinated / closed / rule broken / invented perk | 0 / 0 / 0 / 0 % (158) | 0 / 0 / 0 / 0 % (161) |
| LLM picks dropped as hallucinated (before guards) | 0% | – |
| reasons rewritten by the copy guard | 10 | – |
| Choose: chip offered | 86.7% | 90% |
| Choose: top card = chip tapped | 66.7% | 70% |
| Choose: historical partner in the 3 | 80% | 83% |
| Match: top pick = historical partner | 83.3% | 83.3% |
| Match: historical partner in the 3 | 93.3% | 93.3% |
| latency p50 / p95 / max | 3.2 / 6.2 / 16.4 s | 0.45 / 0.78 / 3.6 s |

| older: v3 eval, no LLM, search v1.3 (before the re-ingest) | result |
|---|---|
| hallucinated / closed / rule broken / invented perk | 0 / 0 / 0 / 0 % (161 suggestions) |
| generic-perk wording mismatch | 0.6% (1 non-pilot bakery) |
| Choose: chip offered / top card = chip tapped / historical partner in 3 | 90% / 70% / 83% |
| Match: top pick = historical partner / in the 3 / empty (closing ≤15 min after arrival) | 83% / 93% / 2 |
| latency p50 / p95 | 0.40 s / 1.0 s |

## padosi-backend — Node.js API (`padosi-ai/backend/`)
_Last updated: 2026-11-29 13:40 IST (padosi-backend)_
- **Done:**
  - ✅ API.md **v1.2**, final and additive since v1.0. Postgres+PostGIS in Docker `padosi-postgis` on :5433, holding the full seed (562k txns) plus Casserts demo data.
  - ✅ End-to-end smoke test passes against the **live agent** on both lanes; output below.
  - ✅ All payments (Mulund included) go to the agent. The local PostGIS pick runs only on agent error, a reply over 40 s, or an empty answer.
  - ✅ Only pilot partners (seed `enrolled`, i.e. `pass_ready: true`) get a pass. Others are shown with a default perk `PDEF-<category>` and `409 not_pass_ready`.
  - ✅ Casserts busy peak moved to 16:00 (Spice Route → Casserts at 21:00 now ranks Casserts first)
  - ✅ The backend handles search's 1 km chips: it looks up candidates within 1 km (lat/lon, rules and perks for the agent's 1 km picks), while orb stages still count 500 m. The local fallback skips same-category and non-next-step rivals and widens to 1 km only when 500 m is empty.
- **Doing now:** —
- **Next:** ⬜ one-command start (backend side: `npm run setup && npm run dev`) for the coordinator's script
- **Blocked:** ⛔ user decision needed: should non-pilot shops (not seed-enrolled, default PDEF perk) get one-time passes? The backend switch `PASSES_PILOT_ONLY` defaults to `true` (no pass). padosi-search asked the agent to set `pass_ready:true` for them; I asked the agent to hold until the user decides.
- **Evidence:**
  - 13:35, M00000 (BKC) via backend → source=agent, llm_tools, 7.2 s. Suggestions: M00661 Chai Point 660 m (PDEF-chai), M02625 Cafe Coffee Day 749 m (PDEF-cafe), M00215 Theobroma 716 m (PDEF-bakery), all `pass_ready:false`. No rivals anymore. `POST /passes` → `409 not_pass_ready` (pilot-only).
  - `cd padosi-ai\backend; npm run smoke -- --casserts` (13:05 IST) → **ALL PASSED in 67.9s**. Excerpt:
    ```
    1. Pay ₹420 at M90004 as C900002          PASS payment TLE12DCA50 SUCCESS
    2. stages: finding_nearby 2.9s → checking_open 3.6s → picking_perk 4.3s
       [29.8s] result source=agent latency=25447ms headline="Sweet finish and a chai break, right after lunch?"
       - M90001 Casserts (dessert, 2.4 min) perk="Free topping on any sundae"
       - M90002 Mulund Chai Junction (chai, 2.9 min) · M90005 Daily Grind Coffee (cafe, 3.9 min)
    3. PASS pass PL81AF5CFD code=PDS-FD364A · second pick → 409 pass_already_issued · claim alone: purchases unchanged
    4. PASS FAILED payment → no redemption
    5. PASS redeemed PL81AF5CFD via TL68D33A00 · reuse → pass_redeemed
    6. PASS M90001 "sent to my shop" purchases 6 → 7, sales +₹380 · M90004 "sent to neighbours" 0 → 1
       PASS money.sales ₹2515 = sum of 7 txns · commission_paid ₹125.75 · commission_earned ₹3.9 · fees ₹35 (all = txn sums)
    7. PASS M90001 paused M90004 → 409 partner_paused · daily_limit 0 → 409 daily_limit_reached · reset → pass PDS-71F52D
    ```
  - `npm run smoke` (bandra_west, M00096 → M03044 Birdy's Bakery) → **ALL PASSED in 47.5s**, source=agent, latency 17.1 s. M03044 purchases 0 → 1, M00096 sent 0 → 1, money ₹380 / ₹19 / ₹5.
  - City-wide, non-pilot M00000 (BKC), 13:10: the agent returned nothing, so the local fallback suggested M01062 O22 - Trident (`pass_ready:false`, PDEF-restaurant). `POST /passes` → `409 not_pass_ready`.
  - 13:20 re-check of M00000: source=agent (llm_tools), and it **still suggests rivals** O22 Bar Lounge (bar) and O22 - Trident / Maya - Trident (restaurant), all `pass_ready:false`. The agent isn't passing search's 1 km chip `radius_m` yet. Reported to padosi-search; it's an agent-side fix.
  - `npm run smoke -- --casserts` (13:22) → **ALL PASSED in 19.4s**, source=agent, latency 5.2 s, Casserts first. A run just before it fell back locally after 0.9 s while the agent was briefly unreachable; the fallback worked.
- **Unverified:** latency under load (live agent took 17–37 s per call, and one call hit the 40 s fallback); two phones redeeming the same pass at the same moment (the row lock is in place but untested); recommendations for lane merchants other than Casserts.

## padosi-backend-dashboard — merchant dashboard APIs v1.4 (`padosi-ai/backend/src/dashboardApi.ts`)
_Last updated: 2026-11-29 18:45 IST (backend v1.4 session)_
- **Done:**
  - ✅ API.md **v1.4** contracts (commit 156757b), implemented and live on :3000 (commit 8343a38).
  - ✅ `GET /merchant/forecast?period=week|month`: actual to date + projected period total, low/high band, daily series. Method: same-weekday average of the previous 4 weeks × run rate (period's last ≤7 completed days vs their own 4-week same-weekday baseline, clamped 0.5–1.5). Uses only `transactions` + `v_visits`. Stored in `merchant_revenue_forecasts`, reused < 10 min (`refresh=1` forces).
  - ✅ `GET /merchant/forecast/history?period=week`: stored snapshots, newest first.
  - ✅ `GET /merchant/referrals/earnings?period=today|week|month`: referrals I sent / received per visit, totals, per-partner rollups. Totals equal `/merchant/money`.
  - ✅ `GET/PATCH /merchant/settings`: profile, hours (split-shift `slots`), perk text/active, referral prefs, notifications, payout (SIMULATED). New `merchant_settings` table. Name/address/category/hours/perk write through to `merchants`/`merchant_hours`/`perks`, so `/merchant/me` and `/merchants/:id` stay consistent. `perk.active:false` → category default perk (`perk_of`). `accept_referrals:false` blocks passes to the shop (`blockedPartners` → `partner_paused`). `default_daily_limit` applies to partners without their own limit. Bad input → `400 bad_settings` with the field named.
  - ✅ Demo re-seed (`wipeDemo`) also clears M9* rows from the two new tables.
- **Doing now:** —
- **Unverified:** the search/agent services read perks/hours from seed CSVs, so settings edits show in backend-sourced data (`/merchant/me`, `/merchants/:id`, pass issuance, local fallback) but not inside agent-picked suggestion text until those services reload. `max_walk_min` and notifications are stored only.
- **Evidence:**
  `curl -H "X-Merchant-Id: M90001" localhost:3000/merchant/forecast?period=week` (trimmed):
  ```json
  {"range":{"to":"2026-11-30 00:00:00","from":"2026-11-23 00:00:00"},"forecast_id":5,"cached":true,"generated_at":"2026-11-29 18:28:14","actual_to_date":{"net_inr":107157.1,"transactions":321,"padosi_net_inr":14011.1,"referral_visits":44,"total_sales_inr":107992,"platform_fees_inr":220,"referral_sales_inr":14846,"commission_paid_inr":742.3,"commission_earned_inr":127.4}}
  {"projected_total":{"net_inr":117177.76,"padosi_net_inr":15303.76,"referral_visits":49,"total_sales_inr":118082,"platform_fees_inr":245,"referral_sales_inr":16208,"commission_paid_inr":810.39,"commission_earned_inr":151.15},"low":{"net_inr":115898.76,"total_sales_inr":116803},"high":{"net_inr":118456.76,"total_sales_inr":119361},"run_rate":0.92}
  [{"date":"2026-11-28","kind":"actual","actual_inr":13167,"amount_inr":13167,"projected_inr":null,"referral_sales_inr":1508},{"date":"2026-11-29","kind":"partial","actual_inr":7190,"amount_inr":17280,"projected_inr":17280,"referral_sales_inr":2896}]
  ```

  Cross-check (live :3000) against `/merchant/money` and `/merchant/referrals/earnings`, same period:

  | merchant | period | actual sales | projected (low–high) | run rate | referral sales | comm. earned | comm. paid | fees | padosi net (= money.net_inr) | all three agree |
  |---|---|---|---|---|---|---|---|---|---|---|
  | M90001 | week | ₹107992 | ₹118082 (116803–119361) | 0.92 | 14846 | 127.4 | 742.3 | 220 | 14011.1 (14011.1) | yes |
  | M90001 | month | ₹520859 | ₹546284 (544483–548085) | 0.91 | 85408 | 806.45 | 4270.4 | 1265 | 80679.05 (80679.05) | yes |
  | M90004 | week | ₹177800 | ₹189266 (183656–194876) | 1.04 | 802 | 346.55 | 40.1 | 5 | 1103.45 (1103.45) | yes |
  | M90004 | month | ₹772764 | ₹809052 (802676–815428) | 1 | 6108 | 2034.25 | 305.4 | 45 | 7791.85 (7791.85) | yes |

  `/merchant/referrals/earnings?period=week` (M90001): totals, top partner, newest referral I sent:
  ```json
  {"sent_by_me":{"passes_issued":29,"paid_visits":14,"partner_sales_inr":2548,"commission_earned_inr":127.4},"sent_to_me":{"passes_issued":89,"paid_visits":44,"sales_inr":14846,"commission_paid_inr":742.3,"platform_fees_inr":220},"net_commission_inr":-834.9}
  {"merchant_id":"M90004","name":"Spice Route Kitchen","sent_by_me":{"passes_issued":2,"paid_visits":1,"partner_sales_inr":802,"commission_earned_inr":40.1},"sent_to_me":{"passes_issued":32,"paid_visits":20,"sales_inr":6931,"commission_paid_inr":346.55,"platform_fees_inr":100},"net_commission_inr":-406.45}
  {"txn_id":"TL72500005","ts":"2026-11-29 17:05:20","pass_id":"PL8ED701A0","pass_issued_at":"2026-11-29 17:04:39","customer_id":"C900001","partner_merchant_id":"M90002","partner_name":"Mulund Chai Junction","amount_spent_inr":30,"commission_earned_inr":1.5}
  ```

  `/merchant/forecast/history?period=week` (M90001): 2 stored snapshots; newest `{"forecast_id":5,"generated_at":"2026-11-29 18:28:14","period_start":"2026-11-23","period_end":"2026-11-30","actual_total_sales_inr":107992,"projected_total_sales_inr":118082,"low_total_sales_inr":116803,"high_total_sales_inr":119361,"projected_net_inr":117177.76,"projected_referral_sales_inr":16208,"projected_commission_earned_inr":151.15,"run_rate":0.92}`
  - PATCH validation (live): `{"referrals":{"max_walk_min":99}}` → `400 {"error":"bad_settings","message":"referrals.max_walk_min must be a whole number 1-30"}`; overlapping slots → `400 hours[1].slots overlap`; unknown key → `400 Unknown field foo`. Round trip on M90004 (rename, close Sunday, perk off, accept_referrals off) showed up in `/merchant/me` (perk fell back to `PDEF-restaurant`), `/merchants/M90004` and `blockedPartners('M90001')` → `partner_paused`. M90004 was restored to its seed values afterwards.

## padosi-app — Flutter app (`padosi-ai/app/`)
_Last updated: 2026-11-29 15:02 IST_
- **Done:**
  - ✅ 15:00: the bottom bar is hidden during payment (amount → paid → suggestions → pass → redeem), like Paytm. Android back steps back inside the flow. Screenshot `screenshots/scan2/n01-amount-no-nav.png`.
  - ✅ "Can't reach Padosi" after the user's scan: the phone's USB link dropped (adb `offline`, then `unauthorized`), which removes `adb reverse`, so localhost:3000 was gone. It's back now. The app now re-checks the backend on any network error and also tries `PADOSI_API_FALLBACK` (built with `http://10.2.30.102:3000`, the laptop Wi-Fi). ⚠️ The Wi-Fi path is unverified: the phone (10.2.30.110) can't ping the laptop, so this network probably isolates clients. USB stays the demo path.
  - ℹ️ Shared folder: padosi-voice is also editing `padosi-ai/app` (lib/features/voice, flutter_webrtc → APK 105 MB). I asked it to coordinate installs.
  - ✅ **14:45: Pay works like Paytm (user's request): scan a QR or search, then type the amount.** No fixed shop list and no fixed amounts. Pay → "Scan QR to pay" (mobile_scanner camera) **or** "find the shop" (city-wide `GET /merchants?q=`) → keypad amount → pay. Redeeming: "Scan Casserts QR to pay" (checks the QR is the pass's shop) or "Can't scan? Pay Casserts here" → keypad amount. A Padosi shop QR is `padosi://pay?m=<merchant_id>`. It also opens from the phone's own camera (Android intent filter + iOS URL scheme), cold or warm. A plain UPI QR is matched by its `pn` name or an `M…` id in `tn`/`tr`. Unit tests for the parser: 6/6 tests pass, `flutter analyze` is clean.
  - ✅ Seen on the phone (14:32–14:45): search "spice" → Spice Route Kitchen → typed ₹785 → paid → Dessert → Casserts pass PDS-EA2BC6 → "Can't scan?" → typed ₹340 → Visit confirmed. Backend: `GET /passes/PDS-EA2BC6` = redeemed, `redeemed_amount_inr` 340. Deep link `adb shell am start -d "padosi://pay?m=M90004"` from a cold start → splash → "Paying Spice Route Kitchen". Camera denied → "Camera access is off, search by name instead". Screenshots: `padosi-ai/app/screenshots/scan/s01…s16`.
  - ✅ Demo QR sheet for the 7 Mulund shops (inline SVG, prints, no network): `padosi-ai/app/demo-qr/shop-qr-codes.html`, generated by `dart run tool/shop_qr_svg.dart`.
  - ⚠️ Not yet: a real camera scan of a printed QR (the camera permission is granted on the phone, but nobody has pointed it at the sheet yet).
  - ✅ **14:15: the app is now customer-only (user's request).** Nav is Home · Pay · My passes. Removed: Dashboard, My shop / partners / recommendation / rules, the "Ask Padosi" assistant (chat + voice), the speech/TTS packages and the mic permission (Android + iOS), and the shop-owner option at registration. The merchant side lives in `merchant-web`. The removed code is archived in `padosi-ai/app/archive/merchant-assistant-2026-11-29.zip`. New: customer Home (Pay a shop, passes ready to use, how it works) and My passes (`GET /me/passes`: ready / used / expired; tap a ready pass → QR → pay there to redeem). `flutter analyze` → No issues, 2/2 tests pass.
  - ✅ Seen on the phone (14:12–14:13, release APK): Home → Pay ₹650 at Spice Route → Dessert → orbs → Casserts → pass PDS-751F04 → **Passes tab** (1 ready + history: used PDS-FD26D3 "paid ₹260", 2 expired) → tap the pass → QR → Pay ₹260 at Casserts → "Visit confirmed". Screenshots: `padosi-ai/app/screenshots/customer/c01…c08`.
  - ℹ️ Real model? Next-stop suggestions: yes. Backend `source: agent`, `agent_mode: llm_json`, 2–6 s (agent LLM `nemotron-3.5-super-vl-120b` via `ai.siddh.dpdns.org`). In the 14:13 phone run the app showed "Picked without the AI this time" because the agent on :8002 restarted at 14:13:07 (its log starts then), so the backend used its local pick. Two curl replays right after came back `agent`. The removed in-app assistant used fixed rules, not an LLM.
  - ✅ **Redesign verified on the real phone** (M2004J19PI, Android 11, release APK built 13:55, live backend over `adb reverse tcp:3000 tcp:3000`). Driven with adb, in order: splash → login (OTP demo) → Dashboard (live) → Pay at Spice Route ₹650 → Next stop? → Dessert → orbs with live stages → Casserts "Best fit" → pass **PDS-FD26D3** with QR → Pay ₹260 at Casserts → "Visit confirmed" → My shop (week + Today) → Assistant (typed question)
  - ✅ Both owners see the visit (backend at 13:58): Casserts today `sent_to_me` went from 7/4/₹1,486 to **8/5/₹1,746**, Spice Route today `sent_by_me` = 1/1/₹260, and `GET /passes/PDS-FD26D3` = redeemed. The phone's My shop "Today" shows the same 8 / 5 / ₹1,746 and "Spice Route Kitchen sent you 1 pass holder. 1 bought". Week view 92/45/₹15,058 and 28/13 matches `/merchant/summary?period=week`. The assistant's "Spice Route… 32 sent, 20 bought (63%), ₹6,911" matches `by_partner`.
  - ✅ Fallback on the phone: non-pilot suggestions (Morbiwala, Kothari Niwas, `pass_ready:false`) now show "Not on Padosi yet · no pass, just a tip" and can't be tapped. If `POST /passes` returns `409 not_pass_ready`, that shop is dropped and the rest stay ("…isn't a Padosi partner yet"). Before the fix this was a generic "That didn't go through" with a no-Wi-Fi icon and a useless "Try again" (screenshot `…-BEFORE-fix.png`).
  - ✅ Bugs fixed today: splash content was left of centre (Column shrink-wrap); launch window was black in night mode (night theme now light, `forceDarkAllowed=false`); hero stats misaligned when a label wraps; demo owner was "Casserts Owner", so the greeting read "Good afternoon, Casserts" (now "Priya Mehta"); **Android default base URL was `10.0.2.2` (emulator only)**, so a fresh install on the phone fell back to sample data. Now `localhost:3000` (works through `adb reverse`); one failed health probe no longer locks the session to sample data (health timeout 8 s, re-probes every 10 s in Auto mode). `flutter analyze` → No issues found.
  - ✅ Rest of the redesign seen on the phone (14:00): Account settings (profile, voice-assistant settings, notifications, Connection = Live, log out), **dark theme** (Dashboard, My shop, Account; then switched back to Light), log out → **registration** screen (shop owner / customer, not submitted) → log back in. Screenshots `phone-12`…`phone-16`.
  - ✅ Installed on the user's Android phone (M2004J19PI, Android 11), connected to the live backend over `adb reverse`
  - ✅ Customer loop on Flutter web against the live backend: pay → Dessert → orbs with live stages → Casserts suggestion → pass PDS-FFF414 with QR → Pay at Casserts → "Visit confirmed"
  - ✅ `flutter analyze` → No issues found (after the restructure too) · Paytm theme (#00B9F1 accent, navy headings, light by default)
- **Doing now:** —
- **Next:** ⬜ fallback states live on the phone (paused / none open / expired; not-pass-ready done) · ⬜ iOS needs a Mac to build. (Partner approval and voice are no longer app work: merchant side = merchant-web.)
- **Blocked:** none. Notes for everyone: (1) the phone has MIUI dark-mode "adjust contrast" on (`dark_mode_contrast_enable=1`), which puts a `MiuiContrastOverlay` over every app, so **all phone screenshots look grey**. That's the phone, not the app. (2) adb reconnects drop `adb reverse`; re-run `adb reverse tcp:3000 tcp:3000` if the app shows "Sample data". (3) At 13:35 Docker Desktop was stopped and `padosi-postgis` was down (backend `/health` db=down). I started Docker Desktop; the container came back healthy. (4) Several sessions run `POST /demo/reset`; a reset wipes live passes, so check "both owners see it" right after the visit.
- **Evidence:** `padosi-ai/app/screenshots/phone-*.png` (01 splash, 02 login/OTP/dashboard, 03 pay, 04 orbs, 05 suggestions + non-pilot cards, 06 pass PDS-FD26D3, 07 visit confirmed, 08/09 My shop week/today, 10 assistant, 11 not-pass-ready before the fix). Four of them were sent to the user.

## padosi-merchant-web — Next.js dashboard, Paytm theme (`padosi-ai/merchant-web/`)
_Last updated: 2026-11-29 13:50 IST (padosi-merchant-web)_
- **Dev URL:** http://localhost:3100. Start it with `cd padosi-ai\merchant-web; npm run dev`. Port 3100, because the backend uses 3000. Demo views: `/` (live, falls back to sample data if the backend is down), `/?data=mock`, `/?shop=new` (first use).
- **Done:**
  - ✅ **18:35 IST: Settings page `/settings`** (merchant-web commit `d12f2c9`, nested repo `master`, local only: merchant-web has no remote and the outer repo ignores it). Sections: shop profile, opening hours (per day, closed toggle, past-midnight hint, copy Monday), perk on/off + text, referral prefs (accept on/off, default daily limit, max walk), partners (pause/resume + per-partner daily limit), rules (reuses `Rules.tsx`), notifications, payouts (UPI ID + settlement, badge "SIMULATED · no real money", never asks for card/bank numbers). Each section has its own Save, "✓ Saved" / error line, field validation mirroring the API.md v1.4 400 rules, and Undo.
    - **Live** against `GET/PATCH /merchant/settings` (badge "Saved to Padosi backend"). Falls back to sample settings kept in this browser (badge "Sample settings · saved in this browser only") on 404 / backend offline or `?data=mock`.
    - Evidence (M90001 Casserts, in-app browser): bad phone `123` → "Fix the highlighted fields". Then saved: phone `+91 98200 12345`, description, Sunday closed, perk "Free topping with any sundae", default limit 15, max walk 6, daily summary off, UPI `casserts@paytm` settlement daily; Spice Route limit 12; Baker's Basket paused; rule "Don't send my customers to bars" → "Saved: Never: bar (understood by AI)". After reload all values were still shown, and `GET /merchant/settings` / `/merchant/partners` returned them. Phone width 375 px: no horizontal scroll. `npm run build` is clean (`/settings` 8.1 kB).
  - ✅ `npm run build` and `npm run lint` are clean (12:35 IST). Dev output goes to `.next-dev` and builds go to `.next`, so a build no longer breaks a running dev server. That clash caused the unstyled page the user saw at 12:28.
  - ✅ Read-only views verified against the LIVE backend (badge "Demo shop · simulated Paytm payments"): hero, referrals both ways, money tiles, money sheet (42 payments = ₹701.25 "Matches total"), partner table and partner detail. No horizontal scroll at 360, 390 or 1280 px (scrollWidth equals the viewport width).
  - ✅ Recommendation edit → approve → "Awaiting partner approval" → demo partner approve → "Live", plus pause and daily limit, tested in MOCK mode only.
  - ✅ **LIVE mutations (13:42–13:45 IST)**, clicked in the built-in browser at 390 px against :3000 (not `?data=mock`), each checked with curl right after:
    1. Edit + approve: Review change → limit 15 → 12 → "Save and approve" → badge "Awaiting Spice Route Kitchen approval". API: `RC71E1C7 awaiting_partner_approval terms.daily_limit=12 approved_at=13:42:51`. M90004 `daily_limit` still 8 (correctly not applied yet).
    2. Demo partner approve → "Live" + "Applied to your partnership settings", partner card shows "AI offer: live". API: `RC71E1C7 active partner_approved_at=13:43:10`, `M90004 daily_limit 12 paused False`.
    3. Pause Mulund Chai Junction (toggle) → "Partnership paused" / "Paused by you". API: `M90002 paused True limit 20`.
    4. Daily limit − ×3 → 17. API: `13:45:07 M90002 daily_limit 17`. Then the new "Reset to default (20)" link. API: `M90002 daily_limit 20` (`PATCH {"daily_limit":null}`).
  - ✅ Bugs fixed: (a) a stale recommendation id gave a raw `recommendation_not_found` (404). Another session's `POST /demo/reset` at 13:41:53 replaced `RCEA86D4` while my sheet was open. Now the dashboard reloads the current suggestion and says "This suggestion was replaced by a newer one…" (seen live). (b) There was no way to reset a daily limit to the default. Added "Reset to default (20)" (shown only when the limit isn't 20; sends `daily_limit: null`; the mock store matches). (c) Errors from the demo "partner approves" button were swallowed; now shown under the card. (d) `npm run lint` was failing with 2184 problems because it linted the generated `.next-dev/` folder; added that folder to the eslint ignores.
  - ✅ 13:48 IST: `npm run lint` → exit 0 · `npm run build` → "Compiled successfully", exit 0 · `npx tsc --noEmit` → exit 0.
- **Doing now:** —
- **Next:** ⬜ a real phone browser · ⬜ a live refresh (polling/SSE) so changes made by other sessions show without reloading
- **Blocked:** none. Heads-up for the coordinator: several sessions are calling `POST /demo/reset` on the shared backend (13:41:53, 13:44:20). Each call wipes the others' live demo state mid-test (my first pause/limit run was undone by one). Worth one owner, or a per-merchant reset, before the demo.
- **Evidence:** `padosi-ai/merchant-web/screenshots/` (phone-390-hero, phone-390-money-sheet, phone-390-first-use, desktop-1280-top, desktop-1280-money-ai, desktop-1280-partners). All of these use live data except first-use, which is sample data by design.
  - Live mutation screenshots in the same folder, in order: `live-1-before-proposed-{390,1280}.png` → `live-2-review-sheet-edit-390.jpg` → `live-2-awaiting-partner-{390,1280}.png` → `live-3-live-{390,1280}.png` + `live-3-live-pane-390.jpg` → `live-4-pause-before-pane-390.jpg` / `live-4-pause-after-pane-390.jpg` / `live-4-paused-1280.png` → `live-6-limit-17-pane-390.jpg` / `live-6-limit-17-1280.png` → `live-7-limit-reset-pane-390.jpg` / `live-7-limit-reset-1280.png`. The `.png` files are full-page headless Chrome at exactly 390 or 1280 px. The `-pane-390.jpg` files are the in-app browser at 390 px. The 1280 partner table shows "12/day · AI offer: live" and "Paused by you".
  - Curl used for each check: `curl -H "X-Merchant-Id: M90001" http://localhost:3000/merchant/recommendation` and `.../merchant/partners/M90002` (or `/merchant/partners`).
- **Unverified:** a real phone browser. The dashboard doesn't auto-refresh, so a reset by another session only shows after a reload or the next action.

## padosi-voice — Customer voice agent (`padosi-ai/voice/`, `agent/padosi_agent/voice/`, `app/lib/features/voice/`)
_Last updated: 2026-11-29 16:50 IST (session padosi-voice, continuation)_
- **Stack:** Dograh (local docker, VAD + turn-taking + barge-in) → Sarvam STT `saaras:v3` auto-language / TTS `bulbul:v3` (ElevenLabs automatic fallback) → our agent `/voice/v1/chat/completions` (dev instance **:8022**) → tools over backend `/me/spend`, `/me/payments`, `/me/passes`, next stop. customer_id comes from the signed voice token (app login), never from speech.
- ✅ **Live call on the phone (16:12):** WebRTC to Dograh over adb reverse (8022, 8000, 3478 TURN). Real speech "how much I spent in last week?" → `get_spend_summary(last_week)` → spoken "four thousand seven hundred and ninety-three rupees … 14 payments" = backend `/me/spend?period=last_week` 4793 / 14.
- ✅ **Language fix (16:20):** Sarvam auto-ID wrote the user's Hindi in Gujarati script, so replies came in Gujarati/English. Now: Gujarati/Bengali/Gurmukhi/Odia script → Devanagari, replies only in English / Hindi / Hinglish, STT `saaras:v3`. Test: Gujarati-script input → `hi`, answer in Hindi.
- ✅ **Streaming (16:28):** sentences stream to TTS as soon as each passes the number guard, plus an instant acknowledgement while tools run. First audio text 3.9 s → **0.5 s** (`first_ms=498` in agent log); full answer ~3 s.
- ✅ **ElevenLabs fallback:** `provider.py` checks Sarvam credits (≤ every 5 min, background); on 402/403/429/quota it switches Dograh to ElevenLabs (scribe_v2_realtime + eleven_flash_v2_5). CLI switch tested both ways; ended on Sarvam.
- ✅ **Wake-word question, agent side (16:40):** `POST /voice/session {wake:true}` + `/utterance` (WAV said after "Paytm") → STT → the call's first line answers it. Test: "पेटीएम, मैंने इस हफ्ते कितना खर्च किया?" → Hindi answer ₹3,698 / 14 payments; English the same.
- ✅ **Without USB (16:46):** fresh APK installed (old one uninstalled). Phone unplugged → `POST /voice/session` arrived via the Cloudflare tunnel (`voice-hackathon.nodestack.dpdns.org`), Dograh signaling via `dograh-hackathon…`, ICE completed through coturn, greeting generated. Call audio without the cable needs the phone on the **same Wi-Fi as the laptop or Tailscale on** (TURN can't go through Cloudflare).
- ✅ **Reliability:** `voice/watchdog.ps1` (own window) keeps adb reverse, the agent :8022 and the backend :3000 up; tools retry once; app retries session start and reconnects the event stream. Earlier "can't reach" / "trouble getting data" came from agent restarts and the backend being down.
- ✅ **Wake word "Paytm" (Vosk, offline, native Kotlin):** 28/30 detected, 1/54 false accepts on 84 test clips (`voice/WAKEWORD.md`). Listens only while the app is open; Account → toggle.
- 🟡 On the phone, not yet seen by me: new glow, nav bar hidden, wake word firing, auto-close. Commits d557b1a, 6bdf9f5, 08919a5.
- **Next:** user test: "Paytm, how much did I spend this week?" and "पेटीएम, मैंने इस हफ्ते कितना खर्च किया?" → expect ₹3,698 / 14 payments (backend `/me/spend?period=week` now).

## merchant-revenue — Revenue & referrals page (`padosi-ai/merchant-web/src/app/revenue`, `src/components/revenue`, `src/lib/api/revenueApi.ts`)
_Last updated: 2026-11-29 ~18:45 IST (session merchant-revenue-page)_
- ✅ `/revenue` (week/month switch, `?m=` and `?period=` in the URL) with **live** backend v1.4 data: `/merchant/money`, `/merchant/forecast`, `/merchant/forecast/history?period_start=`, `/merchant/referrals/earnings`. Every block shows a Live / Sample badge; each endpoint falls back to deterministic sample data if it fails.
- ✅ Numbers checked against the API for M90001 (Casserts), week: total ₹1,07,992 (= `actual_to_date.total_sales_inr`), referral sales ₹14,846 (44), commission earned +₹127.40 (14), paid −₹742.30, fees −₹220, Padosi net ₹14,011.10; expected ₹1,18,082 (₹1,16,803–₹1,19,361); referral earnings totals match `totals`. Month: total ₹5,20,859, expected ₹5,46,284.
- ✅ Nav links Dashboard / Revenue / Settings (`NavLinks` in `Header.tsx`). Phone width 375 px: no horizontal scroll. `next build` passes.
- Screenshots: `padosi-ai/merchant-web/evidence/revenue-week-desktop.jpg`, `revenue-month-phone.jpg`.
- ⚠️ merchant-web is its own local git repo (ignored by the main repo, no remote): page committed there as `ff65f7d`; not pushed anywhere. `Header.tsx` is still uncommitted there (the whole `src/components/` is untracked, owned by the dashboard session).
- ✅ **Public URL (18:40):** https://dashboard-hackathon.nodestack.dpdns.org (Dashboard, /revenue, /settings), live data via `https://api-hackathon.nodestack.dpdns.org`. Production build in `C:/Users/Asus/padosi-dashboard-prod` on 127.0.0.1:3101 (dev :3100 untouched); route added to tunnel `padosi` (`~/.cloudflared/padosi.yml`, backup `padosi.yml.bak-dashboard`). `merchant-web/deploy/watchdog.ps1` (hidden) restarts `next start` and the tunnel if they die; log `C:/Users/Asus/padosi-dashboard-prod-watchdog.log`. It's a snapshot: run `merchant-web/deploy/deploy.ps1` to ship newer dashboard changes. Not on Cloudflare Pages: pages render per request (`?m=`, `?data=`), which Pages can't serve without a static-export rewrite.

## padosi-dashboard — HTML prototype (`padosi-ai/dashboard/`)
_Last updated: 2026-11-29 12:30 IST (written by coordinator)_
- **Status:** ⛔ stopped by the user partway through. `padosi-dashboard.html` exists (60 KB) but hasn't been verified or published.
- **Next:** keep it as a reference for the Next.js dashboard, unless the user wants it finished.

---

## Proposals for the roadmap
_(Any session: add a line with your name, the change and why.)_
- **padosi-app:** Real Paytm QRs carry a UPI id, not a Padosi id. Proposal: backend adds `upi_id` to merchants (+ `GET /merchants?upi_id=`) so the app can match any Paytm QR exactly. Today it matches by name. merchant-web could show each shop's Padosi QR (`padosi://pay?m=<id>`) for the counter.
- **padosi-search:** Phase 2 "Decide: send Mulund payments through the agent". Search is now city-wide, so I propose replacing that with "send **all** payments through the agent, with the backend's local pick as the fallback". This needs (a) a backend fallback for default perks `PDEF-<category>` and (b) one end-to-end run on a non-lane merchant.
- **padosi-backend:** Phase 2: tick "Decide: Mulund via the agent" and "Smoke test recorded". Done: all payments go to the agent and the local pick is the fallback; evidence is in the padosi-backend section. Before every demo, run `POST /demo/reset` (3 s): it regenerates Casserts data up to "now", so "Today" isn't empty.
- **padosi-app:** ~~Phase 3: Padosi Assistant in the app~~. Withdrawn at 14:15: the user wants the Flutter app customer-only (pay → suggestion → pass → redeem). The assistant/merchant code is archived in `app/archive/`.
- **padosi-backend:** Decision for the user: passes for non-pilot shops. Recommendation: keep them pilot-only (`PASSES_PILOT_ONLY=true`). A shop that hasn't joined can't honour a perk or pay the visit fee. Non-pilot shops are still suggested, so "whole areas" keeps working; they just get no pass.
- **padosi-search:** Phase 1 latency. Search is ~250 ms warm, so nearly all of the 7.6 s p50 is LLM time. Latency work belongs in the agent (fewer LLM rounds, or streaming), not in search.

# Padosi backend (Node 20 + TypeScript + Fastify + Postgres/PostGIS)

API contract: [`../API.md`](../API.md). Serves everything on **http://localhost:3000**.

## Run
```
cd padosi-ai/backend
npm install
copy .env.example .env        # set LLM_API_KEY if you want LLM rule parsing (heuristic parser otherwise)
npm run setup                 # docker compose up db (PostGIS on :5433) + load seed + backend tables + Casserts demo (~1 min)
npm run dev                   # http://localhost:3000
npm run smoke                 # full loop vs the live agent on :8002 (search :8001 must be up too)
npm run smoke -- --casserts   # same loop on the Mulund/Casserts demo lane
```
- `npm run seed:demo` (or `POST /demo/reset`) rebuilds only the Casserts/Mulund demo data relative to *now* and clears
  everything created live. Re-run it on demo day so "Today" has data.
- Postgres image: `docker/Dockerfile` = local `pgvector/pgvector:pg17` + PostGIS from the PGDG apt repo, because pulling
  `postgis/postgis` from Docker Hub failed on this machine (TLS interception). With a working Docker Hub you can swap in
  `image: postgis/postgis:16-3.4` in `docker-compose.yml`. Port 5433 because 5432 is already used locally.

## Layout
| File | What |
|---|---|
| `scripts/migrate.ts` | seed `schema.sql` + every `\copy` from `load.sql` (via COPY FROM STDIN), `sql/backend.sql`, demo seed |
| `sql/backend.sql` | own tables: `live_passes`, `redemptions` (paid-visit ledger), `partner_settings`, `next_stop_sessions`, `recommendations`; views `v_passes`, `v_visits`; `is_open()` |
| `src/demoSeed.ts` | Casserts `M90001` + 6 Mulund neighbours `M90002`–`M90007` (invented names), 160 customers, 35 days of payments/passes ending now |
| `src/nextstop.ts` | agent proxy, SSE stages, local PostGIS fallback, owner pause/limit/rule filtering |
| `src/passes.ts` | pay, issue pass (advisory lock per receiving shop for the daily limit), redeem |
| `src/merchantApi.ts` | summary, money, partners |
| `src/recommend.ts` | one data-driven recommendation + approval flow |
| `src/rules.ts` | plain-language rule → JSON (LLM, heuristic fallback) |

## Business assumptions (config, labelled in `/merchant/money`)
`COMMISSION_RATE=0.05` (receiving shop pays 5 % of the referred bill to the sending shop) and
`FEE_PER_PAID_VISIT_INR=5` (platform fee per paid visit, the deck's placeholder). Only a SUCCESS payment that redeems a
pass counts as a visit; a claimed pass never does. Seed redemptions and live ones are valued with the same config rate.

## Notes
- Times are IST local (`timestamp` without tz), same as the seed.
- New owner rules are enforced by this backend (it re-filters agent output); the search service's index only knows
  the seed rules.
- City-wide (`ENROLLED_ONLY=false`, matches search CONTRACT v1.3): every payment goes to the agent, including Mulund.
  The local PostGIS pick (`source: "local_fallback"`) answers when the agent errors, times out (`AGENT_TIMEOUT_MS`, 40 s)
  or returns nothing. Shops without a perk row get a category default from `default_perks` (`PDEF-<category>`, same as search).

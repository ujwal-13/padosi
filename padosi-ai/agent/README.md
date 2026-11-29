# Padosi suggestion agent (`:8002`)

Right after a customer pays, `POST /suggest` returns the "Next stop?" chips and up to 3 walkable partner suggestions.
It combines the Qdrant search service (`:8001`, contract in `../CONTRACT.md` v1.1/v1.2) with an LLM (any
OpenAI-compatible endpoint):

1. **Gather (search service)** - chips from `GET /categories/next` (category prior, only categories with an eligible
   partner), candidates from `POST /search` with `category`, `exclude_merchant_ids`, `enrolled_only`,
   `arrive_in_min` (open *and* not closing when the customer arrives, busyness on arrival), owner rules enforced.
   Plus the customer's own Padosi history (taps, partners visited / ignored), strictly before the payment time.
2. **Judge (LLM)** - sees chips + top-4 candidates per chip with our `agent_rank`, picks one per chip (+ backups),
   writes the card copy; may call `search_nearby` to refine (e.g. "something cold").
3. **Fuse + ground** - final pick per chip = customer-experience fit (0.40 closeness exp(-d/300), 0.30 quiet on
   arrival, 0.10 live busy/quiet fit, 0.10 rating, perk, -0.25 if closing within 30 min, +/-0.05 visited / ignored
   before) + `LLM_PICK_BONUS` (0.06) for the LLM's choice. Cards follow chip order. Facts come from search only;
   copy with invented perks, discounts, raw scores or negative remarks is replaced by a template.

```
app.py                         FastAPI: POST /suggest, GET /health, CORS *
padosi_agent/agent.py          gather -> LLM judge -> fuse + ground; prompts; deterministic fallback
padosi_agent/profile.py        customer history from next_stop_prompts + passes (leak-free: only before `ts`)
padosi_agent/llm.py            openai SDK client + robust JSON extraction
padosi_agent/search_client.py  SEARCH_MODE=stub|http (+ /categories/next, /merchant)
padosi_agent/stub_search.py    local stand-in for the search service from seed CSVs (same shape, incl. arrival fields)
eval_suggest.py                30-transaction eval (safety, chips, matching, latency, pilot metrics)
dev/mock_llm.py                scripted fake OpenAI endpoint for offline tests (no API key)
```
Tuning knobs (`.env`): `ARRIVE_IN_MIN` (15), `LLM_PICK_BONUS` (0.06), `LLM_MAX_TOKENS` (2000), `LLM_TOOL_MODE`,
`LLM_BUDGET_S` (3.5 s total LLM time per request, then template copy), `LLM_TOOLS_ONLY_FOR_QUERY` (1: the LLM gets
`search_nearby` only when the customer typed a query, so a normal tap is ONE LLM call), `CATNEXT_CACHE_S` (120),
`MERCHANT_CACHE_S` (30). Use `SEARCH_URL=http://127.0.0.1:8001`: on Windows `localhost` tries `::1` first and every
new connection pays ~2 s. The headline is guarded too: it must talk about the first card's category, otherwise it is
replaced by that category's template ("Chai break? Chai Point is 9 min away").

## Run (PowerShell, from `padosi-ai\agent`)
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env   # set LLM_BASE_URL / LLM_API_KEY / LLM_MODEL, SEARCH_MODE=http once :8001 is up
.venv\Scripts\python -m uvicorn app:app --port 8002
```
```powershell
Invoke-RestMethod -Method Post http://localhost:8002/suggest -ContentType application/json -Body '{"paid_merchant_id":"M02026","amount_inr":850,"ts":"2026-11-21T21:15:00"}'
.venv\Scripts\python eval_suggest.py --n 30
```
No key handy? `LLM_TOOL_MODE=off` (deterministic), or run the mock: `.venv\Scripts\python -m uvicorn dev.mock_llm:app --port 8009`
with `LLM_BASE_URL=http://localhost:8009/v1 LLM_MODEL=mock` (`mock-hallucinate`, `mock-notools`, `mock-garbage` exercise the guards).

## Request / response  (Pay -> **Choose -> Match** -> Prove)
Request: `{paid_merchant_id, lat?, lon?, amount_inr?, ts?, user_query?, customer_id?, chosen_category?, exclude_merchant_ids?}`
(`ts` naive = IST, default now; lat/lon default to the paid merchant).
- **Choose** (no `chosen_category`): returns up to 3 `chips` (from the search service's `/categories/next`; a
  `user_query` category goes first) + one suggestion per chip, in chip order. The app adds its own "Skip" chip.
- **Match** (`chosen_category` = tapped chip): up to 3 suggestions in that category only.
- **Fallback**: partner closed / sold out / declined -> call again with `exclude_merchant_ids` for the next eligible stop.
  Nothing eligible -> `{suggestions: [], chips: [], headline: <polite closing line>, pass_ready: false}`. Never padded.

Response: `{suggestions: [{merchant_id, name, category, walk_min, distance_m, perk_text, busyness_now, reason, confidence, pass_ready}],
headline, chips: [{category, label}], rules_applied: [str], pass_ready, partner_merchant_id, meta}`.
`rules_applied` is safe to show in the app (owner rules + what the search removed). `pass_ready` + `partner_merchant_id`
(top pick) are for the backend that issues the one-time pass; pass/QR and redemption are out of scope here.
`meta` is debug info (source `llm_tools|llm_json|fallback`, tool calls, dropped LLM picks, rewritten reasons, latency).
`sample_response.json` is a real response (deterministic mode, http search).

## How it stays grounded
- The LLM only steers `query / categories / top_k`; lat/lon, paid merchant, time, radius 500 m, `open_only`,
  `enrolled_only` (Padosi partners only) and `chosen_category` are injected by the agent, so owner rules and hours are
  always applied by the search service. The agent re-checks the paid merchant's rules (block/allow categories, max
  distance), enrolment, open_now and `exclude_merchant_ids` before the LLM ever sees a hit.
- The LLM returns only `{merchant_id, reason, confidence}`; name/category/walk/distance/perk are copied from the tool
  result. Any id not returned by a tool call, closed, duplicate or the paid merchant is dropped (`meta.dropped`) and
  the slot is refilled from the deterministic ranking.
- Perks: `perk_text` always comes from the data; a reason that mentions a perk the merchant doesn't have, or calls a
  perk a discount / % off / cashback, is replaced by a template (`meta.reasons_replaced`).
- Busy/quiet fit: the prompt and the deterministic ranking favour low `busyness_now` and high `hour_fit`; reasons say
  "no wait right now" only when the partner is quiet (busyness < 0.35).
- `LLM_TOOL_MODE=auto`: native tool calling → if the model doesn't call the tool / returns bad JSON → JSON mode
  (agent searches overall + likely next categories, LLM only ranks) → if that fails → deterministic top-3
  (search score + 0.3 × NEXT_PRIOR category prior + time-of-day boost + 0.15 × quietness + 0.1 × hour_fit, one per chip first). Dead endpoint / bad key skips straight to deterministic.
- Category priors: `NEXT_PRIOR` from `build_seed.py` (the Sparkov `category_transitions.csv` has no food-level categories, so it isn't used).

## Eval (30 non-skip prompts, 10 per demo lane, seed 7, http search; each replayed as Choose and as Match = 60 requests)
| | Inkling-2-Mini (real LLM, tools) | deterministic (`off`) | scripted mock LLM |
|---|---|---|---|
| answered by the LLM itself (no fallback) | 60/60 | - | 60/60 |
| hallucinated / closed / not enrolled / rule broken / wrong perk / invented perk | all 0% | all 0% | all 0% |
| raw LLM hallucinated ids (before guards) | 0% | - | 0% |
| Choose: customer's chip offered | 97% | 90% | 77% |
| Choose: chips cover the historical options | 93% | 87% | 40% |
| Choose: top-1 category = chip tapped | 60% | 70% | 40% |
| Match: top-1 = historical partner | 87% | 90% | 87% |
| Match: historical partner in the 3 | 100% | 100% | 97% |
| avg tool calls | 1.6 | 1.5 | 2.0 |
| latency p50 / p95 / max | 7.6 / 19.5 / 23.3 s | 48 / 80 ms | 124 / 159 ms |

Match returns <3 in 19/30 cases: often only 1-2 enrolled, open partners exist in that category (no padding).
Caveat: the simulator picked the historical partner with a similar distance/quiet/affinity score, so agreement with
history favours the deterministic ranking and is partly circular; the LLM's value is the chips, copy and judgement.
Pilot metrics in the data: referral acceptance 16.51% (deck 16.5%), pass redemption 45.2% (deck 45%).
`sample_response_llm.json` is a real Inkling-2-Mini response. Details per case: `eval_results/*.json`.
LLM latency is the endpoint's; for the demo, `LLM_TOOL_MODE=json` (1 LLM call) or `off` are faster.

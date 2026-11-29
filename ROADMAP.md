# Padosi — Roadmap

Paytm Build for India AI Hackathon (Mumbai), Track 1: Merchant Growth AI.
**Padosi:** right after a customer pays at a shop with Paytm, the success screen asks "Next stop?". The AI picks an open partner shop within about 500 m and issues a one-time pass. Paying at the partner proves the paid visit, and both owners see it.

How to use these files:
- **ROADMAP.md** (this file) is the plan: the phases, who owns what, and what "done" means. The coordinator session owns it. Sessions don't rewrite it; they propose changes in their own section of PROGRESS.md.
- **PROGRESS.md** is the live status. Each session updates only its own section, with real evidence (a command output, a URL, a screenshot path, numbers).

Status key: ✅ done and verified · 🟡 in progress · ⬜ not started · ⛔ blocked

---

## Architecture

```
Flutter app (padosi-ai/app) ──┐
Next.js merchant dashboard ───┼──► Node.js backend :3000 (padosi-ai/backend)  ── Postgres/PostGIS
(padosi-ai/merchant-web)      │        │  passes, redemptions, ledger, merchant summary,
HTML dashboard prototype ─────┘        │  simulated Paytm payments
(padosi-ai/dashboard)                  ▼
                              LLM agent :8002 (padosi-ai/agent)  ── OpenAI-compatible LLM (Inkling-2-Mini)
                                       ▼
                              Search :8001 (padosi-ai/search)  ── Qdrant (500 m geo + vector search)
                                       ▲
                              Seed data (padosi-seed-data/padosi_seed): 4,062 Mumbai merchants + Mulund demo shops
```

Contracts: `padosi-ai/CONTRACT.md` (search ⇄ agent) · `padosi-ai/API.md` (backend ⇄ app/dashboards)

## Owners

| Area | Session | Folder |
|---|---|---|
| Coordination, roadmap | Padosi hackathon dataset search (this one) | `ROADMAP.md`, `PROGRESS.md` |
| Search + vector DB | padosi-search | `padosi-ai/search/` |
| LLM agent | padosi-agent | `padosi-ai/agent/` |
| Node.js backend | padosi-backend | `padosi-ai/backend/` |
| Flutter app | padosi-app | `padosi-ai/app/` |
| Next.js merchant dashboard (Paytm theme) | padosi-merchant-web | `padosi-ai/merchant-web/` |
| HTML dashboard prototype | padosi-dashboard (stopped) | `padosi-ai/dashboard/` |
| Customer voice agent | padosi-voice | `padosi-ai/voice/` + voice parts of agent/backend/app |

## Phases

### Phase 0 — Data ✅
- [x] Find datasets (Kaggle, Hugging Face, OSM): `padosi-seed-data/PADOSI_DATASETS.md`
- [x] Build seed data: 4,062 merchants, 3 demo lanes, 4 weeks of simulated Paytm payments, prompts, passes, rules
- [x] Mulund demo merchant Casserts (M90001) + 6 neighbours

### Phase 1 — AI core ✅
- [x] Qdrant ingest + 500 m geo search tool, contract v1.3, open/enrolled/rules filters
- [x] LLM agent with tool calling, grounded suggestions, deterministic fallback
- [x] Connected to a real LLM (Inkling-2-Mini via the hackathon key)
- [x] Eval on 30 real payments (60 requests)
- [x] Cut latency: was p50 7.6 s / p95 19.5 s. v4 is live on :8002 since 14:00 (eval p50 1.6 s / p95 3.2 s / max 3.8 s; live BKC check 1.7 s, `llm_json`)

### Phase 2 — Backend ✅
- [x] API.md contract, Node.js backend on :3000
- [x] Customer loop: pay → suggest → pick → pass → redeem
- [x] Merchant summary, money, partners, AI recommendation, partner-approval demo
- [x] Decided: **all** payments go through the agent; the backend's local PostGIS pick is the fallback
- [x] End-to-end smoke test recorded in PROGRESS.md (`npm run smoke -- --casserts`, ALL PASSED)
- [x] Passes stay pilot-only (`PASSES_PILOT_ONLY=true`) by default

### Phase 3 — Apps ✅ (gaps listed)
- [x] Flutter app installed on a real Android phone and connected to the live backend
- [x] Full customer loop tapped through on the phone, with screenshots (`app/screenshots/phone-03…07`, pass PDS-FD26D3 → Visit confirmed)
- [x] ~~Merchant tab on the phone~~ The app is customer-only since 14:13 at the user's request (Home · Pay · My passes); the merchant side is the Next.js dashboard only. Old code in `app/archive/`
- [ ] On the phone, not yet checked: paused / none-open / expired fallbacks; iOS needs a Mac
- [x] Next.js dashboard screenshots at 390 px and 1280 px (`merchant-web/screenshots/`)
- [x] Next.js dashboard verified against the live backend (not mock mode): approve → awaiting → live, pause, daily limit; `merchant-web/screenshots/live-*`
- [x] Picked the Next.js dashboard for the demo; the HTML prototype is reference only

### Phase 4 — Demo readiness 🟡
- [x] One-command start script for all services: `start-all.ps1`
- [ ] (written in `README-DEMO.md`, not yet rehearsed) Scripted demo: lunch at Spice Route → Next stop? → Casserts pass → pay at Casserts → both dashboards update live
- [ ] Partner approval shown live in the demo (the flow works live; not yet rehearsed in the demo)
- [ ] Credits on screen: OpenStreetMap, plus a note that the payment data is simulated (text ready in `README-DEMO.md`)
- [ ] Pitch deck updated with real eval numbers and screenshots
- [ ] Backup demo video recording

### Phase 5 — Customer voice agent ⬜ (session: padosi-voice)
- [ ] Design note `padosi-ai/voice/DESIGN.md`: Dograh hosted pipeline, Sarvam or ElevenLabs STT/TTS, brain in the agent (:8002), where redaction happens
- [ ] Voice tools over the backend: spend summary, recent payments, my passes, next stop (customer_id from the app session, never from speech)
- [ ] PII redaction (Hugging Face model) before the LLM and logs; no audio or transcripts stored
- [ ] Replies in the customer's language (English, Hindi, Hinglish, and other Indian languages)
- [ ] Flutter voice screen with a glow like libraries.dev/voice (rises with the voice, sweeps while thinking)
- [ ] Hands-free: VAD decides when the customer speaks (no tap), barge-in, echo cancellation, auto-close on silence
- [ ] Wake word "Paytm" / "Hey Paytm", detected on the phone (no audio leaves the phone before it fires)
- [ ] End to end on the phone in Hindi and English, hands-free: "Paytm, how much did I spend this week?" gets a spoken answer that matches the backend numbers

## Definition of done (for any checklist item)
An item is ✅ only when the owner has **seen it working** (a command output, a browser pane, the phone) and has put the evidence in PROGRESS.md. "Code written" is 🟡, not ✅.

# Padosi customer voice agent: design note

_v0.2, 2026-11-29 (session padosi-voice). v0.2: Dograh runs **locally in Docker** (user's call, 14:40), not in Dograh's cloud._ All payment data in Padosi is **simulated**. The agent says so if asked
and never claims access to a real bank account. "All my payments" means the customer's Paytm payments in our data.

## 1. What it does
A customer taps the mic on Home and asks, in any Indian language, e.g. "how much did I spend this week?" or
"मैंने इस हफ्ते कितना खर्च किया?". The agent answers by voice from tools over that customer's payments. While the
customer speaks, a coloured glow rises from the bottom of the screen with the mic level. While the agent thinks,
the glow narrows into a beam that sweeps side to side. The live transcript sits centred above it.

## 2. Architecture

```
 Phone (Flutter, lib/features/voice)                     Dograh, local docker (voice/dograh, API :8000, UI :3010)
 ┌───────────────────────────────┐   ② WebRTC audio      ┌────────────────────────────────────────┐
 │ Voice screen (glow, transcript)│◄────────────────────►│ SmallWebRTC transport                   │
 │ flutter_webrtc + WS signaling  │   (SmallWebRTC,      │ VAD + turn-taking                       │
 │ mic level → glow               │    WS /ws/public/    │ STT: Sarvam saarika (or ElevenLabs)     │
 └──────┬─────────────────▲───────┘    signaling/{tok})  │ LLM: "OpenAI" provider, base_url = ③    │
        │① POST /voice/session       │④ SSE /voice/     │ TTS: Sarvam bulbul (or ElevenLabs)      │
        │  X-Customer-Id (app login) │  session/{id}/   └───────────────┬────────────────────────┘
        ▼                            │  events          ③ POST /voice/v1/chat/completions (stream)
 ┌──────────────────────────────────┴─────────────────────────────────▼──────────────────────────┐
 │ Padosi agent (padosi-ai/agent, FastAPI; dev :8022, live :8002) — padosi_agent/voice/          │
 │  session.py   mint/verify HMAC voice token (customer_id, 15 min), in-memory only              │
 │  redact.py    PII redactor: Indian regex+checksums  +  HF NER model  ──► BEFORE LLM & logs   │
 │  brain.py     language detect → Nemotron (same LLM config as /suggest) → tools → spoken reply │
 │  tools.py     get_spend_summary · list_recent_payments · get_my_passes · suggest_next_stop    │
 └──────────────────────────────┬──────────────────────────────────────────────────────────────┘
                                │ HTTP, X-Customer-Id from the verified token (never from speech)
                                ▼
                 Backend :3000  GET /me/spend · GET /me/payments · GET /me/passes · /suggest (agent)
```

① The app asks our agent for a voice session. The customer id comes from the app session header, exactly like
`/me/passes`. The agent mints a signed token `vs_…` holding that id, then calls Dograh's public embed init
(`POST /api/v1/public/embed/init {token, context_variables:{voice_session}}`) server-side and hands the app the
Dograh `session_token` + TURN credentials. No Dograh or Sarvam key ever reaches the phone.

② The app opens Dograh's signaling WebSocket and streams mic audio over WebRTC. Dograh runs VAD, STT and TTS.

③ For every turn Dograh calls our OpenAI-compatible endpoint. Its system prompt carries
`voice_session={{initial_context.voice_session}}`; the agent verifies that token to get the customer id. A spoken
"my customer id is C123" is ignored. Then: redact → reason with tools → stream the reply text back to Dograh for TTS.

④ The app listens to the agent's per-session event stream for the (redacted) transcript, "thinking" and the reply
text, so the transcript and the thinking sweep don't depend on Dograh's data channel.

### Local Dograh specifics (v0.2)
- `voice/dograh/`: Dograh's official `docker-compose.yaml` + our `docker-compose.override.yaml` (ports moved off our
  5432, container name clash fixed, **coturn** added, audio upload off). Start: `cd voice/dograh; docker compose up -d`.
- Dograh → agent: `http://host.docker.internal:8022/voice/v1` (no public tunnel needed), auth `VOICE_LLM_KEY`.
- Phone → Dograh over USB: `adb reverse tcp:8000` (signaling), `tcp:3478` (TURN over TCP; media is relayed by coturn
  into the docker network, because the container's own WebRTC addresses are unreachable from the phone), `tcp:8022`
  (our agent: session + transcript events).
- `voice/dograh_setup.py` sets the org to BYOK (LLM = our endpoint, STT/TTS = Sarvam), creates the workflow and the
  embed token, and writes their ids to `voice/.env`.

## 3. Where redaction happens
`redact()` runs on every user message inside `/voice/v1/chat/completions`, **before** anything else touches it:
before the Nemotron call, before any log line, before the transcript event goes to the app. Only redacted text
is logged (`voice.turn` log lines show the redacted transcript and the entity counts, never the original).

Redactor = two layers:
1. **Rules with validation** (deterministic, fast): Indian mobile numbers (+91/0 prefixes, spaced), UPI IDs
   (`name@okhdfc`, `98…@paytm`), Aadhaar (12 digits, Verhoeff checksum), PAN (`ABCDE1234F`), card numbers (Luhn),
   bank account numbers (9–18 digits near "account/khata/A/C"), IFSC, email, also Devanagari digits.
2. **Hugging Face NER model** for names and addresses in English, Hinglish and Indic scripts. Candidates evaluated
   in `voice/redaction_eval/` on a multilingual sample set; the winner and its scores are recorded in §8.

Placeholders are typed (`[PHONE]`, `[UPI_ID]`, `[NAME]`…), so the LLM still understands the sentence.
Merchant names are not PII; a small allow-list (shop names from the customer's own payments) keeps them.

## 4. Keep no data
- No audio is stored by us: audio goes phone ⇄ Dograh only; our agent never sees audio.
- No transcripts stored by us: sessions live in a process-memory dict with a 15-minute TTL, deleted on hang-up
  (`DELETE /voice/session/{id}`) or expiry. Nothing goes to Postgres, files or the eval logs.
- Logs: redacted text only, and `VOICE_LOG_TEXT=0` drops even the redacted text (counts only).
- Dograh (local): `ENABLE_CALL_RECORDING_UPLOAD=false` (no audio files), and 30 s after every hang-up the agent runs
  `voice/dograh/purge_runs.sh`, which blanks the run's logs/context/transcript in Dograh's Postgres and deletes
  transcript/recording objects in its MinIO. Telemetry off (`ENABLE_TELEMETRY=false`). Everything stays on this PC.

## 5. Provider choice: Sarvam by default, ElevenLabs as the alternative
**Default: Sarvam AI** for both STT (`saarika:v2.5`, language `unknown` = auto-detect) and TTS (`bulbul`).
Reasons: built for the 10 Indian languages we need plus Indian English and code-mixed Hinglish; Indian voices;
reads ₹ amounts and Indian number grouping naturally; data processed in India. Dograh lists Sarvam natively
(saarika:v2.5 / saaras:v3 STT, bulbul:v3 / v4-flash TTS: hi, bn, gu, kn, ml, mr, od, pa, ta, te, en).
**Alternative: ElevenLabs** (`scribe_v2_realtime` STT with `auto`, multilingual TTS). One voice auto-detects the
language from the reply text, which is handy for switching languages mid-call; weaker on Indic accents and
fewer native Indic voices. Switch with `VOICE_PROVIDER=sarvam|elevenlabs` in `voice/.env`; `voice/dograh_setup.py`
pushes the matching STT/TTS settings to the Dograh workflow.
Open point to check once keys exist: whether Dograh passes Sarvam's detected language to bulbul per turn. If not,
the reply script is fixed by our brain (it answers in the customer's language) and we pick bulbul's language per
session from the app's language (Hindi default), or switch TTS to ElevenLabs for fully automatic switching.

**Automatic fallback when Sarvam runs out of credits** (`agent/padosi_agent/voice/provider.py`): before each Dograh
call, `ensure_provider()` sends Sarvam a 2-character TTS probe at most once per 5 min (capped at 1.5 s; a timeout keeps
the current provider). A 402/403/429 or a credits/quota error switches Dograh to ElevenLabs (`scribe_v2_realtime` auto +
`eleven_flash_v2_5`, voice Sarah) via `dograh_setup.apply_provider()`; a later good probe switches back. Log line:
`voice.provider switched sarvam->elevenlabs reason=...`. Pin with `VOICE_PROVIDER_FORCE=sarvam|elevenlabs`; switch by
hand with `python voice/dograh_setup.py sarvam|elevenlabs`.

## 6. What each third party receives
| Party | Receives | Does not receive |
|---|---|---|
| **Dograh (local docker, this PC)** | Live mic audio, raw STT transcript, our reply text, the opaque `vs_` token; purged after each call | — nothing leaves the PC through Dograh except the Sarvam calls below |
| **Sarvam / ElevenLabs** (via Dograh, our key) | Audio for STT; reply text for TTS | customer id, tool data beyond the reply |
| **LLM host** (Nemotron via `ai.siddh.dpdns.org`, `agent/.env`) | **Redacted** transcript, the system prompt, tool results (amounts, shop names, dates, categories) | audio, unredacted text, phone/UPI/Aadhaar/PAN/card/account numbers, the customer's name |
| **Hugging Face** | Nothing at runtime: the model is downloaded once and runs locally on CPU | — |
| **Tunnel** | Not used (Dograh is local) | — |

Known gap: Dograh's STT step sees the raw transcript (it has to), and Sarvam receives the audio and our reply text.
Redaction protects everything after STT: the LLM host, our logs and the app's transcript stream. Sarvam's own
retention is governed by its API terms (not configurable from here).

## 7. Keys and accounts needed (the user creates them; Claude never does)
Put them in `padosi-ai/voice/.env` (gitignored; template `voice/.env.example`):
- `DOGRAH_API_KEY` from the **local** Dograh UI (http://localhost:3010 → API Keys); `DOGRAH_EMBED_TOKEN` and
  `DOGRAH_WORKFLOW_ID` are written by `dograh_setup.py`. ✅ added 15:40.
- `SARVAM_API_KEY` (dashboard.sarvam.ai) — default; and/or `ELEVENLABS_API_KEY`. Pushed into Dograh as BYOK. ✅ Sarvam added.
- `VOICE_TOKEN_SECRET` (any random string) for the voice-session tokens.

## 8. Results (filled in as built)
- Redactor evaluation: see `voice/redaction_eval/RESULTS.md`.
- Tools against the live backend, end-to-end phone runs: see `voice/evidence/` and PROGRESS.md `padosi-voice`.

## 9. Hands-free conversation and the "Paytm" wake word (requirements added 15:55 by the coordinator)

### 9.1 Hands-free (no tap to speak)
- **Already in place server-side:** Dograh's pipecat pipeline runs Silero VAD + turn detection
  (`turn_stop_strategy`, `smart_turn_stop_secs`, default 2 s) and interruptions (`allow_interrupt: true` on our node):
  when the customer speaks over the reply, TTS is cut and the agent listens. The app streams continuously once the
  call is open, so there is no tap-to-talk at all.
- **Echo cancellation:** the WebRTC capture uses Android's voice-communication mode with AEC/NS/AGC on
  (`echoCancellation`, `noiseSuppression`, `autoGainControl`), so the agent's own TTS doesn't trigger VAD.
- **On-device VAD gate (to build):** Silero VAD (ONNX, ~2 MB) on the phone; while it says "no speech" the outgoing
  track is muted (WebRTC then sends comfort-noise/silence frames, which Dograh's VAD still reads as silence, so
  end-of-turn keeps working). Only speech audio leaves the phone.
- **Glow:** rises with the mic level while VAD is active, sweeps while the agent thinks (our `thinking` event), calm
  low glow driven by the TTS level while it speaks.
- **Auto-close:** no speech for 9 s after the agent finishes → hang up (purge runs) → back to wake-word listening.

### 9.2 Wake word "Paytm" / "Hey Paytm"
- **On-device only.** Until the wake word fires, no audio leaves the phone: no Dograh, no Sarvam, no agent. Detection
  runs in the app process on 16 kHz frames that are discarded immediately.
- **Recommendation: Picovoice Porcupine** (custom keyword "Paytm", plus "Hey Paytm"), because it has an official
  Flutter SDK (`porcupine_flutter`), a small CPU footprint, good accuracy on short brand words, and a keyword trained in
  seconds in its console without collecting data. Licence: free tier for personal/non-commercial use with a per-device
  AccessKey; a product launch needs a commercial licence. **Needs the user to create a Picovoice account, the
  AccessKey and the `.ppn` keyword file (Android); Claude doesn't create accounts.**
  Alternative: **openWakeWord** (Apache-2.0, fully open). No Flutter SDK: we'd run its mel-spectrogram, embedding and
  classifier ONNX models via `onnxruntime` in Dart and train a custom "paytm" classifier on synthetic TTS clips
  (Sarvam bulbul voices give Indian accents). It needs more work and a training run, and accuracy is untested for
  2-syllable words.
- **Scope:** foreground only (app open). Background listening needs an Android foreground service with a persistent
  notification; it's optional and needs the user's go-ahead before it's built.
- **Evaluation plan:** false accepts and false rejects on a small set: several speakers/accents, background noise,
  look-alikes ("paytime", "pay them", "PTM", "Patym").
- **Settings:** Account → "Wake word 'Paytm'" toggle (default on), mic permission prompt and a denied state.

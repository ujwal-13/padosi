"""Configure the local Dograh (docker, voice/dograh) for the Padosi voice agent. Idempotent.

  1. Org model config -> BYOK pipeline: LLM = our agent's OpenAI-compatible endpoint, STT/TTS = Sarvam (or ElevenLabs)
  2. Workflow "Padosi voice" (startCall agent node whose prompt carries {{initial_context.voice_session}})
  3. Embed token for that workflow (the agent uses it server-side; the phone never sees a key)
Writes DOGRAH_WORKFLOW_ID and DOGRAH_EMBED_TOKEN into voice/.env. Keys are read from voice/.env, never printed.
Usage (from padosi-ai/agent):  .venv\\Scripts\\python ..\\voice\\dograh_setup.py
"""
import json
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ENV = HERE / ".env"
cfg = {k: v for k, v in dotenv_values(ENV).items() if v}
BASE = cfg.get("DOGRAH_BASE_URL", "http://localhost:8000").rstrip("/") + "/api/v1"
H = {"X-API-Key": cfg["DOGRAH_API_KEY"]}
AGENT_FOR_DOGRAH = cfg.get("VOICE_PUBLIC_URL", "http://host.docker.internal:8022").rstrip("/")
PROVIDER = cfg.get("VOICE_PROVIDER", "sarvam")
TTS_LANG = cfg.get("VOICE_TTS_LANGUAGE", "hi-IN")
c = httpx.Client(timeout=30, headers=H)


def ok(r: httpx.Response, what: str):
    if r.status_code >= 400:
        sys.exit(f"{what} failed: {r.status_code} {r.text[:400]}")
    return r.json() if r.content else {}


# 1. models
if PROVIDER == "elevenlabs":
    stt = {"provider": "elevenlabs", "api_key": cfg["ELEVENLABS_API_KEY"], "model": "scribe_v2_realtime", "language": "auto"}
    tts = {"provider": "elevenlabs", "api_key": cfg["ELEVENLABS_API_KEY"], "model": "eleven_flash_v2_5",
           "voice": cfg.get("ELEVENLABS_VOICE", "21m00Tcm4TlvDq8ikWAM"), "speed": 1.0}
else:
    stt = {"provider": "sarvam", "api_key": cfg["SARVAM_API_KEY"], "model": "saarika:v2.5", "language": "unknown"}
    tts = {"provider": "sarvam", "api_key": cfg["SARVAM_API_KEY"], "model": "bulbul:v3",
           "voice": cfg.get("SARVAM_VOICE", "priya"), "language": TTS_LANG, "speed": 1.0}
llm = {"provider": "openai", "api_key": cfg.get("VOICE_LLM_KEY", "padosi"), "model": "padosi-voice",
       "base_url": f"{AGENT_FOR_DOGRAH}/voice/v1"}
body = {"version": 2, "mode": "byok", "byok": {"mode": "pipeline", "pipeline": {"llm": llm, "stt": stt, "tts": tts}}}
ok(c.put(f"{BASE}/organizations/model-configurations/v2", json=body), "model config")
eff = ok(c.get(f"{BASE}/organizations/model-configurations/v2"), "read config")["effective_configuration"]
print("models:", {k: {kk: vv for kk, vv in (eff.get(k) or {}).items() if kk in ("provider", "model", "language", "voice", "base_url")}
                  for k in ("llm", "stt", "tts")})

# 2. workflow
PROMPT = ("voice_session={{initial_context.voice_session}}\n"
          "You are Padosi, a voice assistant for the customer's own (simulated) Paytm payments. "
          "The Padosi agent behind this LLM endpoint answers; keep the voice_session line unchanged.")
definition = {
    "nodes": [
        {"id": "start", "type": "startCall", "position": {"x": 0, "y": 0},
         "data": {"name": "Padosi", "prompt": PROMPT, "allow_interrupt": True, "add_global_prompt": False}},
        {"id": "end", "type": "endCall", "position": {"x": 420, "y": 0},
         "data": {"name": "Bye", "prompt": "Say a short goodbye in the customer's language.", "add_global_prompt": False}},
    ],
    "edges": [{"id": "e1", "source": "start", "target": "end",
               "data": {"label": "Done", "condition": "The customer says goodbye or wants to end the call"}}],
}
wf_id = cfg.get("DOGRAH_WORKFLOW_ID")
existing = {w["id"]: w for w in ok(c.get(f"{BASE}/workflow/fetch"), "list workflows")} if wf_id else {}
if wf_id and int(wf_id) in existing:
    ok(c.put(f"{BASE}/workflow/{wf_id}", json={"name": "Padosi voice", "workflow_definition": definition}), "update workflow")
else:
    wf_id = str(ok(c.post(f"{BASE}/workflow/create/definition", json={"name": "Padosi voice", "workflow_definition": definition}),
                   "create workflow")["id"])
pub = c.post(f"{BASE}/workflow/{wf_id}/publish")
print("workflow:", wf_id, "publish:", pub.status_code)

# 3. embed token (no domain list = any origin; the token itself stays on the PC)
tok = c.get(f"{BASE}/workflow/{wf_id}/embed-token")
data = tok.json() if tok.status_code == 200 and tok.content else None
if not data or not (data.get("token") or data.get("embed_token")):
    data = ok(c.post(f"{BASE}/workflow/{wf_id}/embed-token", json={"allowed_domains": [], "expires_in_days": 365}), "embed token")
embed = data.get("token") or data.get("embed_token")
print("embed token: set" if embed else f"embed token: missing in {list(data)}")

# write back
lines, seen = ENV.read_text().splitlines(), set()
for i, line in enumerate(lines):
    k = line.split("=", 1)[0]
    if k == "DOGRAH_WORKFLOW_ID":
        lines[i] = f"DOGRAH_WORKFLOW_ID={wf_id}"; seen.add(k)
    if k == "DOGRAH_EMBED_TOKEN" and embed:
        lines[i] = f"DOGRAH_EMBED_TOKEN={embed}"; seen.add(k)
for k, v in (("DOGRAH_WORKFLOW_ID", wf_id), ("DOGRAH_EMBED_TOKEN", embed)):
    if k not in seen and v:
        lines.append(f"{k}={v}")
ENV.write_text("\n".join(lines) + "\n")
print("voice/.env updated")

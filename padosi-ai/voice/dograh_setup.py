r"""Configure the local Dograh (docker, voice/dograh) for the Padosi voice agent. Idempotent.

  1. Org model config -> BYOK pipeline: LLM = our agent's OpenAI-compatible endpoint, STT/TTS = Sarvam (or ElevenLabs)
  2. Workflow "Padosi voice" (startCall agent node whose prompt carries {{initial_context.voice_session}})
  3. Embed token for that workflow (the agent uses it server-side; the phone never sees a key)
Writes DOGRAH_WORKFLOW_ID and DOGRAH_EMBED_TOKEN into voice/.env. Keys are read from voice/.env, never printed.
Usage (from padosi-ai/agent):
  .venv\Scripts\python ..\voice\dograh_setup.py                      full setup (provider = VOICE_PROVIDER, default sarvam)
  .venv\Scripts\python ..\voice\dograh_setup.py sarvam|elevenlabs    only switch STT/TTS provider (apply_provider)
Importable: `from dograh_setup import apply_provider` (the agent's voice/provider.py uses it for the credit fallback).
"""
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ENV = HERE / ".env"
PROVIDERS = ("sarvam", "elevenlabs")


def _cfg() -> dict:
    return {k: v for k, v in dotenv_values(ENV).items() if v}


def _client(cfg: dict) -> tuple[httpx.Client, str]:
    base = cfg.get("DOGRAH_BASE_URL", "http://localhost:8000").rstrip("/") + "/api/v1"
    return httpx.Client(timeout=30, headers={"X-API-Key": cfg["DOGRAH_API_KEY"]}), base


def ok(r: httpx.Response, what: str):
    if r.status_code >= 400:
        raise RuntimeError(f"{what} failed: {r.status_code} {r.text[:400]}")
    return r.json() if r.content else {}


def pipeline(provider: str, cfg: dict) -> dict:
    """BYOK pipeline body for Dograh's model-configurations/v2."""
    if provider == "elevenlabs":
        # scribe_v2_realtime is the only realtime STT Dograh allows; "auto" detects en/hi.
        # eleven_flash_v2_5 is Dograh's only listed TTS model; it is multilingual (Hindi incl.).
        # Sarah (premade) reads Hindi/Hinglish cleanly; override with ELEVENLABS_VOICE.
        stt = {"provider": "elevenlabs", "api_key": cfg["ELEVENLABS_API_KEY"], "model": "scribe_v2_realtime", "language": "auto"}
        tts = {"provider": "elevenlabs", "api_key": cfg["ELEVENLABS_API_KEY"], "model": "eleven_flash_v2_5",
               "voice": cfg.get("ELEVENLABS_VOICE", "EXAVITQu4vr4xnSDxMaL"), "speed": 1.0}
    elif provider == "sarvam":
        stt = {"provider": "sarvam", "api_key": cfg["SARVAM_API_KEY"], "model": cfg.get("SARVAM_STT_MODEL", "saaras:v3"),
               "language": "unknown"}
        tts = {"provider": "sarvam", "api_key": cfg["SARVAM_API_KEY"], "model": "bulbul:v3",
               "voice": cfg.get("SARVAM_VOICE", "priya"), "language": cfg.get("VOICE_TTS_LANGUAGE", "hi-IN"), "speed": 1.0}
    else:
        raise ValueError(f"unknown provider {provider!r}; use one of {PROVIDERS}")
    agent = cfg.get("VOICE_PUBLIC_URL", "http://host.docker.internal:8022").rstrip("/")
    llm = {"provider": "openai", "api_key": cfg.get("VOICE_LLM_KEY", "padosi"), "model": "padosi-voice",
           "base_url": f"{agent}/voice/v1"}
    return {"version": 2, "mode": "byok", "byok": {"mode": "pipeline", "pipeline": {"llm": llm, "stt": stt, "tts": tts}}}


def apply_provider(provider: str) -> dict:
    """PUT the org model config for `provider` (sarvam|elevenlabs); returns the effective config summary (no keys)."""
    cfg = _cfg()
    c, base = _client(cfg)
    with c:
        ok(c.put(f"{base}/organizations/model-configurations/v2", json=pipeline(provider, cfg)), "model config")
        eff = ok(c.get(f"{base}/organizations/model-configurations/v2"), "read config")["effective_configuration"]
    return {k: {kk: vv for kk, vv in (eff.get(k) or {}).items() if kk in ("provider", "model", "language", "voice", "base_url")}
            for k in ("llm", "stt", "tts")}


def full_setup(provider: str) -> None:
    cfg = _cfg()
    print("models:", apply_provider(provider))
    c, BASE = _client(cfg)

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


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        if arg:
            print("models:", apply_provider(arg))
        else:
            full_setup(_cfg().get("VOICE_PROVIDER", "sarvam"))
    except (RuntimeError, ValueError) as e:
        sys.exit(str(e))

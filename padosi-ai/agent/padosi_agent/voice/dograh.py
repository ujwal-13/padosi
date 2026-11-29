"""Local Dograh (docker, padosi-ai/voice/dograh) glue. Keys stay here; the phone only gets a one-call session token.

Flow (from Dograh's source, api/routes/public_embed.py + webrtc_signaling.py):
  POST /api/v1/public/embed/init {token: <embed token>, context_variables: {voice_session}} -> {session_token, workflow_run_id}
  GET  /api/v1/public/embed/turn-credentials/{session_token}  -> TURN creds (when coturn is on)
  WS   /api/v1/ws/public/signaling/{session_token}: {"type":"offer","payload":{pc_id,sdp,type}} -> answer + ice-candidate
The workflow's agent prompt contains {{initial_context.voice_session}}, which our /voice/v1/chat/completions verifies.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import socket

import httpx

from .env import VOICE_DIR, voice_env

log = logging.getLogger("padosi.voice.dograh")


def _base() -> str:
    return voice_env("DOGRAH_BASE_URL", "http://localhost:8000").rstrip("/")


def _local_ips() -> list[str]:
    """This PC's IPv4 addresses, Tailscale (100.x) first, then LAN; skips loopback/link-local/virtual adapters."""
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        ips = []
    ips = [i for i in ips if not i.startswith(("127.", "169.254.", "172.", "192.168.56."))]
    return sorted(ips, key=lambda i: not i.startswith("100."))


def configured() -> bool:
    return bool(voice_env("DOGRAH_EMBED_TOKEN"))


async def start_web_call(voice_token: str, session_id: str, client_host: str | None = None) -> dict | None:
    """client_host: the host the phone used to reach us (localhost over adb reverse, else the PC's Wi-Fi/Tailscale IP);
    Dograh signaling and TURN are given on that same host so the call works with or without USB."""
    host = (client_host or "localhost").strip("[]")
    if host in ("localhost", "127.0.0.1", "::1"):
        host = "127.0.0.1"
    via_tunnel = not re.fullmatch(r"[\d.]+", host)  # a hostname = the public HTTPS tunnel (phone not on USB/LAN)
    if not configured():
        return None
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"{_base()}/api/v1/public/embed/init", headers={"Origin": "http://localhost"},
                         json={"token": voice_env("DOGRAH_EMBED_TOKEN"),
                               "context_variables": {"voice_session": voice_token}})
        r.raise_for_status()
        init = r.json()
        st = init["session_token"]
        ice: list[dict] = []
        t = await c.get(f"{_base()}/api/v1/public/embed/turn-credentials/{st}", headers={"Origin": "http://localhost"})
        if t.status_code == 200:
            cred = t.json()
            # the phone reaches coturn through `adb reverse tcp:3478` (or the PC's LAN IP): rewrite the host
            # TURN can't go through the HTTPS tunnel: offer every address of this PC (USB/adb, Wi-Fi, Tailscale)
            # and let ICE use whichever the phone can reach
            turn_hosts = ([] if via_tunnel else [host]) + ["127.0.0.1"] + _local_ips()
            default_turn = ",".join(f"turn:{h}:3478?transport=tcp" for h in dict.fromkeys(turn_hosts))
            client_turn = voice_env("DOGRAH_CLIENT_TURN", default_turn)
            ice.append({"urls": [u.strip() for u in client_turn.split(",")], "username": cred.get("username"),
                        "credential": cred.get("password") or cred.get("credential")})
    public = voice_env("DOGRAH_PUBLIC_URL", "https://dograh-hackathon.nodestack.dpdns.org")
    client_base = voice_env("DOGRAH_CLIENT_BASE_URL", public if via_tunnel else f"http://{host}:8000").rstrip("/")
    ws = client_base.replace("https://", "wss://").replace("http://", "ws://")
    return {"session_token": st, "workflow_run_id": init.get("workflow_run_id"),
            "signaling_url": f"{ws}/api/v1/ws/public/signaling/{st}", "origin": "http://localhost",
            "ice_servers": ice, "force_relay": bool(ice) and voice_env("DOGRAH_FORCE_RELAY", "1") != "0"}


async def end_web_call(session_id: str) -> None:
    """The phone closing the WebRTC connection ends the Dograh run. Audio upload is off in our Dograh config;
    ~30 s later (after Dograh writes its end-of-call artefacts) purge_runs.sh wipes transcripts, logs and context."""
    if not configured() or voice_env("DOGRAH_PURGE", "1") == "0":
        return
    asyncio.get_running_loop().create_task(_purge_later())


async def _purge_later(delay: float = 30.0) -> None:
    await asyncio.sleep(delay)
    script = VOICE_DIR / "dograh" / "purge_runs.sh"
    bash = shutil.which("bash") or r"C:\Program Files\Git\bin\bash.exe"
    try:
        proc = await asyncio.create_subprocess_exec(bash, str(script), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
        log.info("voice.dograh purge rc=%s %s", proc.returncode, (out or err).decode(errors="ignore").strip()[:120])
    except Exception as e:  # noqa: BLE001
        log.warning("voice.dograh purge failed: %s", type(e).__name__)

"""Voice sessions: a signed token carries the customer id (from the app's login), never speech.

Process memory only: no DB, no files. A session dies on hang-up (DELETE) or after TTL. It holds no transcripts,
only listeners for the app's event stream and a short-lived cache of tool results.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field

from .env import voice_env

TTL_S = int(os.getenv("VOICE_SESSION_TTL_S", "900"))
TOKEN_RE = re.compile(r"vs_[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")
CID_RE = re.compile(r"^[A-Z]\d{3,9}$")


def _secret() -> bytes:
    return (voice_env("VOICE_TOKEN_SECRET") or "padosi-voice-dev-secret").encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def mint(customer_id: str, session_id: str, exp: int) -> str:
    body = _b64(json.dumps({"c": customer_id, "s": session_id, "e": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest()[:18])
    return f"vs_{body}.{sig}"


def verify(token: str) -> dict | None:
    m = TOKEN_RE.fullmatch(token.strip()) if token else None
    if not m:
        return None
    body, sig = token[3:].split(".", 1)
    good = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest()[:18])
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if data.get("e", 0) < time.time():
        return None
    return data


@dataclass
class VoiceSession:
    session_id: str
    customer_id: str
    expires_at: float
    listeners: list[asyncio.Queue] = field(default_factory=list)
    cache: dict = field(default_factory=dict)  # tool results, (key) -> (t, value)
    turns: int = 0
    lang: str | None = None
    # wake word: the question said right after "Paytm" (transcribed from the phone's upload); the call's opening
    # line answers it instead of a greeting
    first_q: asyncio.Future | None = None


_SESSIONS: dict[str, VoiceSession] = {}


def _gc() -> None:
    now = time.time()
    for sid in [s for s, v in _SESSIONS.items() if v.expires_at < now]:
        end(sid)


def create(customer_id: str) -> tuple[VoiceSession, str]:
    _gc()
    if not CID_RE.match(customer_id):
        raise ValueError("bad customer id")
    sid = "vsn_" + secrets.token_hex(6)
    exp = int(time.time()) + TTL_S
    s = VoiceSession(session_id=sid, customer_id=customer_id, expires_at=exp)
    _SESSIONS[sid] = s
    return s, mint(customer_id, sid, exp)


def from_token(token: str) -> VoiceSession | None:
    data = verify(token)
    if not data:
        return None
    s = _SESSIONS.get(data["s"])
    if s is None:  # agent restarted mid-call: rebuild an empty session from the signed token
        s = VoiceSession(session_id=data["s"], customer_id=data["c"], expires_at=data["e"])
        _SESSIONS[s.session_id] = s
    return s


def get(session_id: str) -> VoiceSession | None:
    _gc()
    return _SESSIONS.get(session_id)


def end(session_id: str) -> bool:
    s = _SESSIONS.pop(session_id, None)
    if not s:
        return False
    for q in s.listeners:
        q.put_nowait({"event": "end", "data": {}})
    s.cache.clear()
    return True


def publish(s: VoiceSession, event: str, data: dict) -> None:
    for q in list(s.listeners):
        try:
            q.put_nowait({"event": event, "data": data})
        except asyncio.QueueFull:
            pass


def active_count() -> int:
    _gc()
    return len(_SESSIONS)

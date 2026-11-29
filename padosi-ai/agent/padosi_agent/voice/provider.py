"""STT/TTS provider fallback for Dograh: Sarvam by default, ElevenLabs when Sarvam is out of credits.

ensure_provider() runs before each Dograh web call. At most once per PROBE_EVERY seconds it sends Sarvam a tiny TTS
request ("ok"); a 402/403/429 or a credits/quota error body switches Dograh's org model config to ElevenLabs via
voice/dograh_setup.py:apply_provider (run in a thread). A later good probe switches back. The probe is capped at
PROBE_TIMEOUT so session start never waits long; a timeout or network error keeps the current provider.
VOICE_PROVIDER_FORCE=sarvam|elevenlabs pins the provider (no probe).
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import time

import httpx

from .env import VOICE_DIR, voice_env

log = logging.getLogger("padosi.voice.provider")

PROBE_EVERY = 300.0
PROBE_TIMEOUT = 1.5
_QUOTA_WORDS = ("credit", "quota", "insufficient", "balance", "limit exceeded", "exhausted")

_state: dict = {"active": None, "checked": 0.0}
_lock = asyncio.Lock()


async def probe_sarvam() -> tuple[bool | None, str]:
    """(True, '') = Sarvam usable; (False, reason) = out of credits/blocked; (None, reason) = unknown (keep current)."""
    key = voice_env("SARVAM_API_KEY")
    if not key:
        return False, "no_key"
    try:
        async with httpx.AsyncClient(timeout=PROBE_TIMEOUT) as c:
            r = await c.post("https://api.sarvam.ai/text-to-speech", headers={"api-subscription-key": key},
                             json={"text": "ok", "target_language_code": voice_env("VOICE_TTS_LANGUAGE", "hi-IN"),
                                   "model": "bulbul:v3", "speaker": voice_env("SARVAM_VOICE", "priya")})
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__
    if r.status_code < 400:
        return True, ""
    text = r.text[:300].lower()
    if r.status_code in (402, 403, 429) or any(w in text for w in _QUOTA_WORDS):
        return False, f"http_{r.status_code}"
    return None, f"http_{r.status_code}"


def _apply(provider: str) -> dict:
    spec = importlib.util.spec_from_file_location("padosi_dograh_setup", VOICE_DIR / "dograh_setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod.apply_provider(provider)


async def _switch(to: str, reason: str) -> None:
    prev = _state["active"] or "sarvam"
    await asyncio.to_thread(_apply, to)
    _state["active"] = to
    log.warning("voice.provider switched %s->%s reason=%s", prev, to, reason)


async def ensure_provider() -> str:
    """Make sure Dograh uses a provider with credits. Never raises; returns the active provider."""
    try:
        forced = voice_env("VOICE_PROVIDER_FORCE").strip().lower()
        if forced in ("sarvam", "elevenlabs"):
            if _state["active"] != forced:
                await _switch(forced, "forced")
            return forced
        async with _lock:
            now = time.monotonic()
            if _state["checked"] and now - _state["checked"] < PROBE_EVERY:
                return _state["active"] or "sarvam"
            _state["checked"] = now
            try:
                good, reason = await asyncio.wait_for(probe_sarvam(), PROBE_TIMEOUT)
            except asyncio.TimeoutError:
                good, reason = None, "timeout"
            active = _state["active"] or "sarvam"  # Dograh is configured for sarvam by dograh_setup.py
            if good is False and active != "elevenlabs" and voice_env("ELEVENLABS_API_KEY"):
                await _switch("elevenlabs", reason)
            elif good is True and active != "sarvam":
                await _switch("sarvam", "recovered")
            elif good is None:
                log.info("voice.provider probe inconclusive (%s), keeping %s", reason, active)
            _state["active"] = _state["active"] or active
            return _state["active"]
    except Exception as e:  # noqa: BLE001 - a failed switch must not block the call
        log.warning("voice.provider ensure failed: %s %s", type(e).__name__, str(e)[:160])
        return _state["active"] or "sarvam"

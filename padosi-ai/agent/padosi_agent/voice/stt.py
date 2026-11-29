"""One-shot speech-to-text for the wake-word utterance (the question said right after "Paytm").
Sarvam saaras:v3 with auto language-ID; ElevenLabs Scribe if Sarvam fails (e.g. out of credits). Audio is never stored."""
from __future__ import annotations

import logging

import httpx

from .env import voice_env

log = logging.getLogger("padosi.voice.stt")


async def _sarvam(wav: bytes) -> str:
    key = voice_env("SARVAM_API_KEY")
    if not key:
        raise RuntimeError("no sarvam key")
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post("https://api.sarvam.ai/speech-to-text", headers={"api-subscription-key": key},
                         files={"file": ("q.wav", wav, "audio/wav")},
                         data={"model": voice_env("SARVAM_STT_MODEL", "saaras:v3"), "language_code": "unknown"})
        r.raise_for_status()
        return (r.json().get("transcript") or "").strip()


async def _elevenlabs(wav: bytes) -> str:
    key = voice_env("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("no elevenlabs key")
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": key},
                         files={"file": ("q.wav", wav, "audio/wav")}, data={"model_id": "scribe_v1"})
        r.raise_for_status()
        return (r.json().get("text") or "").strip()


async def transcribe(wav: bytes) -> str:
    try:
        return await _sarvam(wav)
    except Exception as e:  # noqa: BLE001
        log.warning("voice.stt sarvam failed (%s), trying elevenlabs", type(e).__name__)
        return await _elevenlabs(wav)

"""Voice HTTP API (mounted in app.py).

  POST   /voice/session                 X-Customer-Id (app login) -> voice token + Dograh connection info
  GET    /voice/session/{sid}/events    SSE for the app: user (redacted) / thinking / tool / reply / end
  DELETE /voice/session/{sid}           hang up: forget everything about the session
  POST   /voice/ask                     {token, text}: same brain without audio (app demo mode, tests)
  POST   /voice/v1/chat/completions     OpenAI-compatible endpoint Dograh's LLM step calls (stream or not)
  GET    /voice/v1/models
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import brain, dograh, provider, stt
from .speech import normalize_transcript
from . import session as vs
from .env import voice_env

log = logging.getLogger("padosi.voice")
router = APIRouter()
MODEL_ID = "padosi-voice"


def _token_from(messages: list[dict], header_token: str | None) -> str | None:
    if header_token:
        return header_token.removeprefix("Bearer ").strip() if header_token.startswith(("vs_", "Bearer vs_")) else None
    for m in messages:
        if m.get("role") in ("system", "developer"):
            c = m.get("content")
            text = c if isinstance(c, str) else json.dumps(c)
            hit = vs.TOKEN_RE.search(text or "")
            if hit:
                return hit.group(0)
    return None


@router.post("/voice/session")
async def create_session(request: Request, x_customer_id: str | None = Header(None)):
    cid = (x_customer_id or request.query_params.get("customer_id") or "").strip().upper()
    if not cid:
        raise HTTPException(401, "missing_customer_id")
    try:
        s, token = vs.create(cid)
    except ValueError:
        raise HTTPException(400, "bad_customer_id")
    body = {}
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        pass
    conn = None
    if body.get("wake"):  # opened by the wake word: the phone will upload what was said after "Paytm"
        s.first_q = asyncio.get_running_loop().create_future()
    if not body.get("demo"):
        try:
            asyncio.create_task(provider.ensure_provider())  # Sarvam out of credits -> ElevenLabs (checked in the background)
            conn = await dograh.start_web_call(token, s.session_id, request.url.hostname)
        except Exception as e:  # noqa: BLE001 - the app falls back to demo mode
            log.warning("dograh start failed: %s %s", type(e).__name__, str(e)[:200])
            conn = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    log.info("voice.session start sid=%s dograh=%s", s.session_id, bool(conn and not conn.get("error")))
    return {"session_id": s.session_id, "token": token, "expires_at": int(s.expires_at),
            "events_url": f"/voice/session/{s.session_id}/events", "dograh": conn,
            "note": "Voice runs on simulated Paytm payments. Nothing is stored after the call."}


@router.get("/voice/session/{sid}/events")
async def events(sid: str, token: str):
    s = vs.from_token(token)
    if not s or s.session_id != sid:
        raise HTTPException(403, "bad_token")
    q: asyncio.Queue = asyncio.Queue(maxsize=200)
    s.listeners.append(q)

    async def gen():
        try:
            yield "event: ready\ndata: {}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=10)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'], ensure_ascii=False)}\n\n"
                if ev["event"] == "end":
                    break
        finally:
            if q in s.listeners:
                s.listeners.remove(q)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.delete("/voice/session/{sid}")
async def end_session(sid: str, token: str):
    s = vs.from_token(token)
    if not s or s.session_id != sid:
        raise HTTPException(403, "bad_token")
    await dograh.end_web_call(sid)
    ok = vs.end(sid)
    log.info("voice.session end sid=%s", sid)
    return {"ok": ok}


@router.post("/voice/ask")
async def ask(request: Request):
    b = await request.json()
    s = vs.from_token(str(b.get("token", "")))
    if not s:
        raise HTTPException(403, "bad_token")
    text = str(b.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "missing_text")
    return await brain.answer(s, [{"role": "user", "content": text}])


@router.get("/voice/v1/models")
async def models():
    return {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "padosi"}]}


def _check_key(authorization: str | None):
    want = voice_env("VOICE_LLM_KEY")
    if want and (authorization or "").removeprefix("Bearer ").strip() != want:
        raise HTTPException(401, "bad_api_key")


@router.post("/voice/v1/chat/completions")
async def chat_completions(request: Request, authorization: str | None = Header(None),
                           x_voice_session: str | None = Header(None)):
    _check_key(authorization)
    b = await request.json()
    messages = b.get("messages") or []
    tok = _token_from(messages, x_voice_session)
    s = vs.from_token(tok) if tok else None
    if not s:
        # no verified session -> no customer data; say so instead of guessing an identity
        log.warning("voice.chat no_session (messages=%d)", len(messages))

        async def turn():
            yield "Sorry, I can't see your account in this call. Please open the voice assistant from the Padosi app."
    else:
        def turn():
            return brain.answer_stream(s, messages)
    cid, created = "chatcmpl-" + uuid.uuid4().hex[:20], int(time.time())
    if not b.get("stream"):
        text = " ".join([p async for p in turn()])
        return JSONResponse({"id": cid, "object": "chat.completion", "created": created, "model": MODEL_ID,
                             "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

    def chunk(delta: dict, finish=None) -> str:
        return "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": created, "model": MODEL_ID,
                                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}, ensure_ascii=False) + "\n\n"

    async def gen():
        yield chunk({"role": "assistant", "content": ""})
        # each checked sentence goes out the moment it is ready, so TTS starts on the first one
        async for part in turn():
            yield chunk({"content": part + " "})
        yield chunk({}, "stop")
        if b.get("stream_options", {}).get("include_usage"):
            yield "data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": created, "model": MODEL_ID,
                                         "choices": [], "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}) + "\n\n"
        yield "data: [DONE]\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/voice/session/{sid}/utterance")
async def utterance(sid: str, token: str, request: Request):
    """Wake word: 16 kHz WAV of what the customer said right after "Paytm", recorded on the phone (only after the
    wake word fired). Transcribed here (Sarvam, ElevenLabs as fallback), never stored; the call's opening line
    answers it. Returns only the redacted text."""
    s = vs.from_token(token)
    if not s or s.session_id != sid:
        raise HTTPException(403, "bad_token")
    audio = await request.body()
    text = ""
    if len(audio) > 16000:  # > ~0.5 s of audio
        try:
            text = await stt.transcribe(audio)
        except Exception as e:  # noqa: BLE001
            log.warning("voice.utterance stt failed: %s", type(e).__name__)
    if s.first_q is not None and not s.first_q.done():
        s.first_q.set_result(text)
    red = brain.redact(normalize_transcript(text)).text if text else ""
    log.info("voice.utterance sid=%s bytes=%d text=%r", sid, len(audio), red if brain.LOG_TEXT else "<off>")
    return {"text": red}

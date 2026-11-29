"""Padosi suggestion agent API.  Run:  .venv\\Scripts\\python -m uvicorn app:app --port 8002"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from padosi_agent import config, search_client
from padosi_agent.agent import suggest
from padosi_agent.schemas import SuggestEnvelope, SuggestRequest
from padosi_agent.voice.router import router as voice_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Padosi agent", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(voice_router)  # customer voice agent (padosi-ai/voice/DESIGN.md)


@app.on_event("startup")
def _warm():
    if config.SEARCH_MODE == "stub":
        from padosi_agent.stub_search import get_index
        get_index()  # load CSVs once (~2 s) instead of on the first request
    from padosi_agent.profile import history
    history()  # customer history CSVs, also loaded once
    search_client.health()  # open the search connection before the first customer
    from padosi_agent.voice.redact import redact
    redact("warm up the PII model for Asha Rao")  # load the HF NER model now, not on the first voice turn


@app.get("/health")
def health():
    return {"status": "ok", "search": search_client.health(),
            "llm": {"base_url": config.LLM_BASE_URL, "model": config.LLM_MODEL, "mode": config.LLM_TOOL_MODE}}


@app.post("/suggest", response_model=SuggestEnvelope)
def post_suggest(req: SuggestRequest):
    if search_client.get_merchant(req.paid_merchant_id) is None and config.SEARCH_MODE == "stub":
        raise HTTPException(404, f"unknown merchant {req.paid_merchant_id}")
    out = suggest(req)
    if not out.suggestions and out.meta.error and not out.meta.referrals_paused:
        raise HTTPException(503, f"search unavailable: {out.meta.error}")
    return out


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=config.PORT)

"""Scripted OpenAI-compatible /v1/chat/completions for offline testing of the agent loop (no API key needed).

  .venv\\Scripts\\python -m uvicorn dev.mock_llm:app --port 8009
  then LLM_BASE_URL=http://localhost:8009/v1 LLM_MODEL=mock

Behaviour: turn 1 -> tool call search_nearby({}); turn 2 -> search_nearby({"query": "dessert"});
then answers JSON with the 3 best-scored open results. MOCK_BAD=hallucinate adds a fake merchant first,
MOCK_BAD=notools never calls tools (forces the agent's JSON-mode fallback), MOCK_BAD=garbage returns prose.
"""
import json
import os
import time
import uuid

from fastapi import FastAPI, Request

app = FastAPI()
BAD = {}  # set per request from the model name, e.g. model="mock-hallucinate"


def _resp(msg, finish="stop"):
    return {"id": "mock-" + uuid.uuid4().hex[:8], "object": "chat.completion", "created": int(time.time()), "model": "mock",
            "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


def _answer(results):
    bad = BAD.get("v", "")
    if bad == "garbage":
        return _resp({"role": "assistant", "content": "Sure! I'd go to the dessert place."})
    seen, picks = set(), []
    for h in sorted(results, key=lambda h: -h.get("score", 0)):
        if h.get("open_now") is False or h["merchant_id"] in seen:
            continue
        seen.add(h["merchant_id"])
        perk = f" - {h['perk_text']}!" if h.get("perk_text") else ""
        picks.append({"merchant_id": h["merchant_id"], "confidence": round(0.8 - 0.15 * len(picks), 2),
                      "reason": f"{h.get('walk_min')} min walk to {h['name']}{perk}"})
        if len(picks) == 3:
            break
    if bad == "fakeperk":
        for p in picks:
            p["reason"] = "Free gulab jamun and 20% off for you!"
    if bad == "hallucinate":
        picks.insert(0, {"merchant_id": "M99999", "reason": "Totally real place", "confidence": 0.99})
    return _resp({"role": "assistant", "content": "```json\n" + json.dumps({"headline": "Mock: sweet finish nearby", "suggestions": picks}) + "\n```"})


@app.post("/v1/chat/completions")
async def chat(req: Request):
    body = await req.json()
    msgs = body["messages"]
    BAD["v"] = body.get("model", "").partition("-")[2] or os.getenv("MOCK_BAD", "")
    tool_msgs = [m for m in msgs if m["role"] == "tool"]
    if body.get("tools") and body.get("tool_choice") != "none" and BAD.get("v") != "notools" and len(tool_msgs) < 2:
        args = {} if not tool_msgs else {"query": "dessert", "top_k": 6}
        return _resp({"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_" + uuid.uuid4().hex[:8], "type": "function",
             "function": {"name": "search_nearby", "arguments": json.dumps(args)}}]}, "tool_calls")
    results = []
    for m in tool_msgs:
        results += json.loads(m["content"]).get("results", [])
    if not body.get("tools") or not tool_msgs:
        user = msgs[-1]["content"]
        if "Candidates (from search_nearby):" in user:
            results = json.loads(user.split("Candidates (from search_nearby):\n", 1)[1])["results"]
        elif BAD.get("v") == "notools":
            return _resp({"role": "assistant", "content": '{"headline": "x", "suggestions": []}'})
    return _answer(results)

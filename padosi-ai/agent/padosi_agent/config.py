"""Env-driven settings. Copy .env.example to .env and edit."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

AGENT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(AGENT_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    v = os.getenv(name)
    return v if v not in (None, "") else default


# LLM: any OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter, Ollama, vLLM, ...)
LLM_BASE_URL = _env("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_API_KEY = _env("LLM_API_KEY", "not-needed")  # Ollama/vLLM accept any string
LLM_MODEL = _env("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT_S = float(_env("LLM_TIMEOUT_S", "8"))  # hard budget per LLM call; slower -> deterministic answer
LLM_TEMPERATURE = float(_env("LLM_TEMPERATURE", "0.3"))
LLM_REASONING_EFFORT = _env("LLM_REASONING_EFFORT", "")  # e.g. low / minimal / none for reasoning models
LLM_SYSTEM_PREFIX = _env("LLM_SYSTEM_PREFIX", "")  # e.g. "/no_think" or "detailed thinking off" (Nemotron/Qwen)
try:
    import json as _json
    LLM_EXTRA_BODY = _json.loads(_env("LLM_EXTRA_BODY", "") or "null")  # e.g. {"chat_template_kwargs": {"enable_thinking": false}}
except ValueError:
    LLM_EXTRA_BODY = None
LLM_MAX_TOKENS = int(_env("LLM_MAX_TOKENS", "2000"))  # reasoning models need headroom
# auto  = try native tool calling, fall back to JSON mode if the model/endpoint can't do it
# tools = tool calling only (fail -> deterministic fallback)
# json  = skip tool calling: agent searches itself, LLM only ranks + writes copy (weak models)
# off   = no LLM at all, deterministic top-3 (useful for demos without a key)
LLM_TOOL_MODE = _env("LLM_TOOL_MODE", "auto").lower()
MAX_TOOL_CALLS = int(_env("MAX_TOOL_CALLS", "3"))
# minutes until the customer gets to the partner on top of the walk (finishing up, paying, leaving)
ARRIVE_IN_MIN = int(_env("ARRIVE_IN_MIN", "15"))
# never send someone to a partner that closes within this many minutes of their arrival
MIN_OPEN_AFTER_ARRIVAL = int(_env("MIN_OPEN_AFTER_ARRIVAL", "15"))
# how much the LLM's choice can lift a partner above our data-driven fit score (0 = ignore LLM ranking)
LLM_PICK_BONUS = float(_env("LLM_PICK_BONUS", "0.06"))

# Search service
SEARCH_MODE = _env("SEARCH_MODE", "stub").lower()  # stub | http
# 127.0.0.1, not localhost: on Windows "localhost" tries ::1 first (+2 s per new connection)
SEARCH_URL = _env("SEARCH_URL", _env("PADOSI_SEARCH_URL", "http://127.0.0.1:8001")).rstrip("/")
SEARCH_TIMEOUT_S = float(_env("SEARCH_TIMEOUT_S", "10"))
CATNEXT_CACHE_S = float(_env("CATNEXT_CACHE_S", "120"))  # /categories/next per (merchant, minute)
MERCHANT_CACHE_S = float(_env("MERCHANT_CACHE_S", "30"))  # /merchant/{id} (owner rules) per merchant
# total LLM time per /suggest (all calls); over budget -> same ranking with template copy
LLM_BUDGET_S = float(_env("LLM_BUDGET_S", "3.5"))
# let the LLM call search_nearby only when the customer typed something (else candidates already cover the chips)
LLM_TOOLS_ONLY_FOR_QUERY = _env("LLM_TOOLS_ONLY_FOR_QUERY", "1") not in ("0", "false", "no")

# Seed data (used by the stub search and the eval)
SEED_DIR = Path(_env("PADOSI_SEED_DIR", str(AGENT_DIR.parent.parent / "padosi-seed-data" / "padosi_seed" / "seed")))

PORT = int(_env("AGENT_PORT", "8002"))

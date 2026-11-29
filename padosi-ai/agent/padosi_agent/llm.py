"""Thin wrapper over the `openai` SDK pointed at any OpenAI-compatible endpoint.

Only standard chat.completions features: messages, tools/tool_choice ("auto"/"none"), and
response_format={"type":"json_object"} (optional; dropped automatically if the endpoint rejects it).
"""
from __future__ import annotations

import json
import re

from openai import OpenAI

from . import config

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY,
                         timeout=config.LLM_TIMEOUT_S, max_retries=0)
    return _client


def chat(messages: list[dict], tools: list[dict] | None = None, tool_choice: str | None = None,
         json_mode: bool = False, max_tokens: int | None = None, timeout: float | None = None, stream: bool = False):
    kw: dict = dict(model=config.LLM_MODEL, messages=messages, temperature=config.LLM_TEMPERATURE,
                    max_tokens=max_tokens or config.LLM_MAX_TOKENS)
    if timeout:
        kw["timeout"] = timeout
    if stream:
        kw["stream"] = True
    # optional "think less" knobs for reasoning models (all off by default -> plain OpenAI-compatible request)
    if config.LLM_REASONING_EFFORT:
        kw["reasoning_effort"] = config.LLM_REASONING_EFFORT
    if config.LLM_EXTRA_BODY:
        kw["extra_body"] = config.LLM_EXTRA_BODY
    if config.LLM_SYSTEM_PREFIX and messages and messages[0].get("role") == "system":
        kw["messages"] = [{**messages[0], "content": config.LLM_SYSTEM_PREFIX + "\n" + messages[0]["content"]}] + messages[1:]
    if tools:
        kw["tools"] = tools
        if tool_choice:
            kw["tool_choice"] = tool_choice
    if json_mode:
        try:
            return client().chat.completions.create(**kw, response_format={"type": "json_object"})
        except Exception as e:  # noqa: BLE001 - some endpoints/models don't support response_format
            if "response_format" not in str(e) and "json" not in str(e).lower():
                raise
    return client().chat.completions.create(**kw)


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str | None) -> dict:
    """Pull the first JSON object out of a model reply (handles code fences / chatter / <think> blocks)."""
    if not text:
        raise ValueError("empty reply")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = _FENCE.search(text)
    if m:
        text = m.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("unterminated JSON object")

"""Voice tools. Every number the agent says comes from these calls to the backend (:3000).
The customer id is the verified session's, passed as X-Customer-Id; the LLM cannot choose it."""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from .env import voice_env

log = logging.getLogger("padosi.voice.tools")
BACKEND = voice_env("BACKEND_URL", "http://127.0.0.1:3000").rstrip("/")
PERIODS = ["today", "yesterday", "week", "last_week", "month", "last_month", "last_7_days", "last_30_days", "all"]
CATEGORIES = ["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]

SCHEMAS = [
    {"type": "function", "function": {
        "name": "get_spend_summary",
        "description": "Total the customer spent (SUCCESS Paytm payments), number of payments, biggest payment, "
                       "top categories and top shops, for a period. Optional category or shop filter.",
        "parameters": {"type": "object", "properties": {
            "period": {"type": "string", "enum": PERIODS, "description": "week = this calendar week from Monday"},
            "category": {"type": "string", "enum": CATEGORIES},
            "merchant": {"type": "string", "description": "shop name (or part of it) as the customer said it"},
        }, "required": ["period"]}}},
    {"type": "function", "function": {
        "name": "list_recent_payments",
        "description": "The customer's most recent payments, newest first (shop, amount, time, status).",
        "parameters": {"type": "object", "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            "period": {"type": "string", "enum": PERIODS},
        }, "required": ["limit"]}}},
    {"type": "function", "function": {
        "name": "get_my_passes",
        "description": "The customer's Padosi one-time passes (perks at partner shops): active, redeemed, expired.",
        "parameters": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["active", "redeemed", "expired"]}}}}},
    {"type": "function", "function": {
        "name": "get_my_savings",
        "description": "How much the customer SAVED with Padosi passes: estimated value of the free perks they "
                       "redeemed (perks are extras, not discounts), per period, with the shops and perks.",
        "parameters": {"type": "object", "properties": {
            "period": {"type": "string", "enum": PERIODS, "description": "default all = since they started"}}}}},
    {"type": "function", "function": {
        "name": "suggest_next_stop",
        "description": "Suggest a nearby partner shop to visit next (with its perk), from where the customer last paid.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string", "enum": CATEGORIES}}}}},
]

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=BACKEND, timeout=8.0)
    return _client


async def _get(cid: str, path: str, params: dict | None = None) -> dict:
    r = await client().get(path, params={k: v for k, v in (params or {}).items() if v not in (None, "")},
                           headers={"X-Customer-Id": cid})
    if r.status_code >= 400:
        return {"error": r.json().get("error", f"http_{r.status_code}") if r.content else f"http_{r.status_code}"}
    return r.json()


def _slim_payment(p: dict) -> dict:
    return {k: p.get(k) for k in ("ts", "amount_inr", "status", "merchant_name", "category", "locality")}


async def get_spend_summary(cid: str, period: str = "week", category: str | None = None, merchant: str | None = None) -> dict:
    period = period if period in PERIODS else "week"
    d = await _get(cid, "/me/spend", {"period": period, "category": category, "merchant": merchant})
    if "error" in d:
        return d
    return {k: d.get(k) for k in ("period", "range", "filters", "total_inr", "count", "failed_count", "biggest_payment_inr",
                                  "avg_payment_inr", "last_payment_at", "top_categories", "data_through")} | {
        "top_merchants": [{k: m[k] for k in ("name", "category", "total_inr", "count")} for m in d.get("top_merchants", [])[:3]]}


async def list_recent_payments(cid: str, limit: int = 5, period: str | None = None) -> dict:
    d = await _get(cid, "/me/payments", {"limit": max(1, min(int(limit or 5), 10)), "period": period if period in PERIODS else None})
    if "error" in d:
        return d
    return {"period": d.get("period"), "payments": [_slim_payment(p) for p in d.get("payments", [])]}


async def get_my_passes(cid: str, status: str | None = None) -> dict:
    d = await _get(cid, "/me/passes", {"status": status})
    if "error" in d:
        return d
    passes = d.get("passes", [])
    out = [{"status": p.get("status"), "shop": (p.get("to_merchant") or {}).get("name"), "perk": (p.get("perk") or {}).get("text"),
            "expires_at": p.get("expires_at"), "redeemed_at": p.get("redeemed_at"), "redeemed_amount_inr": p.get("redeemed_amount_inr")}
           for p in passes[:6]]
    return {"count": len(passes), "active": sum(1 for p in passes if p.get("status") == "active"), "passes": out}


async def suggest_next_stop(cid: str, category: str | None = None) -> dict:
    """Reuses the agent's own /suggest logic in-process, from the customer's latest payment."""
    last = await _get(cid, "/me/payments", {"limit": 1})
    pays = last.get("payments") or []
    if not pays:
        return {"error": "no_recent_payment"}
    from ..agent import suggest
    from ..schemas import SuggestRequest
    req = SuggestRequest(paid_merchant_id=pays[0]["merchant_id"], customer_id=cid, amount_inr=pays[0]["amount_inr"],
                         chosen_category=category if category in CATEGORIES else None)
    try:
        env = await asyncio.wait_for(asyncio.to_thread(suggest, req), timeout=12)
    except asyncio.TimeoutError:
        return {"error": "suggest_timeout"}
    return {"from_shop": pays[0]["merchant_name"], "headline": env.headline,
            "suggestions": [{"name": s.name, "category": s.category, "walk_min": s.walk_min, "perk": s.perk_text,
                             "reason": s.reason, "pass_ready": s.pass_ready} for s in env.suggestions[:3]]}


async def get_my_savings(cid: str, period: str = "all") -> dict:
    d = await _get(cid, "/me/savings", {"period": period})
    return {"period": d.get("period"), "total_saved_inr": d.get("total_saved_inr"), "passes_used": d.get("passes_used"),
            "by_shop": [{k: b[k] for k in ("merchant_name", "passes_used", "saved_inr")} for b in d.get("by_shop", [])[:4]],
            "recent": [{"shop": i.get("merchant_name"), "perk": i.get("perk"), "saved_inr": i.get("saved_inr"),
                        "when": i.get("redeemed_at")} for i in d.get("items", [])[:3]],
            "note": "estimated value of free perks; simulated data"}


FUNCS = {"get_spend_summary": get_spend_summary, "list_recent_payments": list_recent_payments,
         "get_my_passes": get_my_passes, "get_my_savings": get_my_savings, "suggest_next_stop": suggest_next_stop}


async def call(cid: str, name: str, args: dict) -> dict:
    fn = FUNCS.get(name)
    if not fn:
        return {"error": f"unknown_tool {name}"}
    t0 = time.perf_counter()
    try:
        try:
            out = await fn(cid, **{k: v for k, v in (args or {}).items() if v is not None})
        except httpx.TransportError:  # backend restarting: one quick retry before giving up
            await asyncio.sleep(0.8)
            out = await fn(cid, **{k: v for k, v in (args or {}).items() if v is not None})
    except TypeError as e:
        out = {"error": f"bad_arguments: {e}"}
    except Exception as e:  # noqa: BLE001
        log.warning("tool %s failed: %s", name, type(e).__name__)
        out = {"error": type(e).__name__}
    log.info("voice.tool %s %s %.0fms", name, {k: v for k, v in (args or {}).items()}, (time.perf_counter() - t0) * 1000)
    return out


async def context_pack(cid: str) -> dict:
    """Pre-fetched at the start of a turn so most questions need a single LLM call."""
    today, week, month, recent, passes = await asyncio.gather(
        get_spend_summary(cid, "today"), get_spend_summary(cid, "week"), get_spend_summary(cid, "month"),
        list_recent_payments(cid, 3), get_my_passes(cid, "active"), return_exceptions=True)
    ok = lambda v: v if isinstance(v, dict) else {"error": type(v).__name__}  # noqa: E731
    return {"spend_today": ok(today), "spend_this_week": ok(week), "spend_this_month": ok(month),
            "recent_payments": ok(recent), "active_passes": ok(passes)}

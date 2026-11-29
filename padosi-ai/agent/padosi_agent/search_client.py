"""search_nearby backend: SEARCH_MODE=stub (local CSVs) or http (padosi-ai/search on :8001)."""
from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from . import config


class SearchError(RuntimeError):
    pass


_http: httpx.Client | None = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(base_url=config.SEARCH_URL, timeout=config.SEARCH_TIMEOUT_S)
    return _http


def search(body: dict) -> dict:
    body = {k: v for k, v in body.items() if v is not None}
    if config.SEARCH_MODE == "stub":
        from .stub_search import get_index
        try:
            return get_index().search(body)
        except (KeyError, ValueError) as e:
            raise SearchError(str(e)) from e
    try:
        r = _client().post("/search", json=body)
    except httpx.HTTPError as e:
        raise SearchError(f"search service unreachable at {config.SEARCH_URL}: {e}") from e
    if r.status_code != 200:
        raise SearchError(f"search {r.status_code}: {r.text[:300]}")
    return r.json()


_cache: dict[tuple, tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def _cached(key: tuple, ttl: float, fn):
    """Tiny TTL cache (chips and paid-merchant facts barely change within a minute; demo taps repeat them)."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    if val is not None:
        with _cache_lock:
            if len(_cache) > 2000:
                _cache.clear()
            _cache[key] = (now, val)
    return val


def categories_next(mid: str, at: str | None = None) -> dict | None:
    """Chips from GET /categories/next, cached per (merchant, minute) for CATNEXT_CACHE_S."""
    return _cached(("catnext", mid, (at or "")[:16]), config.CATNEXT_CACHE_S, lambda: _categories_next(mid, at))


def _categories_next(mid: str, at: str | None = None) -> dict | None:
    """Chips from GET /categories/next (prior-ordered, only categories with an eligible partner now)."""
    try:
        if config.SEARCH_MODE == "stub":
            from .stub_search import get_index
            return get_index().categories_next(mid, at, arrive_in_min=config.ARRIVE_IN_MIN)
        params = {"merchant_id": mid, "arrive_in_min": config.ARRIVE_IN_MIN, **({"at": at} if at else {})}
        r = _client().get("/categories/next", params=params)
        return r.json() if r.status_code == 200 else None
    except Exception:  # noqa: BLE001 - chips fall back to the agent's own prior ordering
        return None


def get_merchant(mid: str) -> dict | None:
    """Paid merchant facts, cached MERCHANT_CACHE_S (owner rule edits show up within that time)."""
    return _cached(("merchant", mid), config.MERCHANT_CACHE_S, lambda: _get_merchant(mid))


def _get_merchant(mid: str) -> dict | None:
    """Basic facts about the paid merchant ({merchant_id, name, category, ...}) or None."""
    try:
        if config.SEARCH_MODE == "stub":
            from .stub_search import get_index
            idx = get_index()
            return idx.merchant_public(mid) if mid in idx.m else None
        r = _client().get(f"/merchant/{mid}")
        if r.status_code != 200:
            return None
        j = r.json()
        return {**j["merchant"], "referral_rules": j.get("referral_rules", [])}
    except Exception:  # noqa: BLE001 - context only, never fatal
        return None


def health() -> dict:
    if config.SEARCH_MODE == "stub":
        return {"status": "ok", "mode": "stub"}
    try:
        return _client().get("/health").json() | {"mode": "http", "url": config.SEARCH_URL}
    except Exception as e:  # noqa: BLE001
        return {"status": "down", "mode": "http", "url": config.SEARCH_URL, "error": str(e)}

"""Customer habits from their own payments: what they usually do NEXT after paying at a given kind of shop.

Example: after a restaurant/shawarma this customer went for coffee (cafe) 4 of 5 times -> lead with cafe, not chai.
Source: the backend's `GET /me/payments` (the customer's simulated Paytm payments, newest first). Two payments count
as one "outing" step when they are on the same day and at most MAX_GAP apart. Only payments before `before` are used.

The score blends three things, so a new customer still gets the city-wide prior and a regular gets their own habit:
  P(c) = (n[cur -> c] + B * share_next(c) + A * prior(c)) / (N[cur] + B + A)
    n[cur -> c]    times they went from the category just paid at to c
    share_next(c)  how often c is their next stop after ANY shop (their general taste)
    prior(c)       city-wide P(next | current) from the seed simulation
"""
from __future__ import annotations

import logging
import os
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

log = logging.getLogger("padosi.habits")
BACKEND = os.getenv("BACKEND_URL", "http://127.0.0.1:3000").rstrip("/")
MAX_GAP = timedelta(hours=3)
A_PRIOR, B_GENERAL = 2.0, 1.5
_CACHE: dict[str, tuple[float, list[dict]]] = {}
_TTL = 120.0

# payment categories -> the next-stop chip categories the agent uses
_ALIAS = {"coffee": "cafe", "tea": "chai", "juice": "beverages", "ice_cream": "dessert", "sweets": "dessert",
          "fast_food": "quick_bites", "street_food": "quick_bites", "shawarma": "quick_bites"}


def _cat(c: str | None) -> str:
    c = (c or "").strip().lower()
    return _ALIAS.get(c, c)


@dataclass
class Habits:
    transitions: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    next_any: Counter = field(default_factory=Counter)
    payments: int = 0

    def score(self, cur: str, c: str, prior: float) -> float:
        cur = _cat(cur)
        n_cur = self.transitions.get(cur, Counter())
        tot_any = sum(self.next_any.values())
        share = self.next_any[c] / tot_any if tot_any else 0.0
        return (n_cur[c] + B_GENERAL * share + A_PRIOR * prior) / (sum(n_cur.values()) + B_GENERAL + A_PRIOR)

    def reason(self, cur: str, c: str, labels: dict[str, str]) -> str | None:
        """Plain-language why, only when the habit is real (seen at least twice)."""
        cur = _cat(cur)
        n_cur = self.transitions.get(cur, Counter())
        if n_cur[c] >= 2:
            return (f"after {labels.get(cur, cur).lower()} this customer went for {labels.get(c, c).lower()} "
                    f"{n_cur[c]} of {sum(n_cur.values())} times")
        if self.next_any[c] >= 3:
            return f"{labels.get(c, c).lower()} is this customer's most frequent next stop ({self.next_any[c]} times)"
        return None


def _fetch(customer_id: str) -> list[dict]:
    hit = _CACHE.get(customer_id)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    seen: dict[str, dict] = {}
    with httpx.Client(timeout=3.0) as c:
        for period in ("all", "month", "last_month", "week", "last_week"):
            try:
                r = c.get(f"{BACKEND}/me/payments", params={"limit": 50, "period": period},
                          headers={"X-Customer-Id": customer_id})
                if r.status_code == 200:
                    for p in r.json().get("payments", []):
                        seen[p["txn_id"]] = p
            except httpx.HTTPError as e:
                log.warning("habits fetch %s failed: %s", period, type(e).__name__)
    rows = sorted(seen.values(), key=lambda p: p["ts"])
    _CACHE[customer_id] = (time.time(), rows)
    return rows


def habits(customer_id: str | None, before: datetime | None = None) -> Habits | None:
    if not customer_id:
        return None
    try:
        rows = _fetch(customer_id)
    except Exception as e:  # noqa: BLE001 - habits are a bonus; never break a suggestion
        log.warning("habits unavailable: %s", type(e).__name__)
        return None
    cut = (before or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    rows = [r for r in rows if r.get("status") == "SUCCESS" and r["ts"] < cut]
    if len(rows) < 2:
        return None
    h = Habits(payments=len(rows))
    for a, b in zip(rows, rows[1:]):
        ta = datetime.strptime(a["ts"][:19], "%Y-%m-%d %H:%M:%S")
        tb = datetime.strptime(b["ts"][:19], "%Y-%m-%d %H:%M:%S")
        if ta.date() != tb.date() or tb - ta > MAX_GAP or a.get("merchant_id") == b.get("merchant_id"):
            continue
        ca, cb = _cat(a.get("category")), _cat(b.get("category"))
        if ca and cb:
            h.transitions[ca][cb] += 1
            h.next_any[cb] += 1
    return h

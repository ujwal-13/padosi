"""Local stand-in for the search service (see padosi-ai/CONTRACT.md v1.1, plus the proposed v1.2 `arrive_in_min`).

Built from seed CSVs: merchants + merchant_hours + hourly_busyness + partner_pairs + perks + referral_rules,
haversine <= radius. Keyword overlap stands in for the vector similarity. Same request/response shape as
the real service so the agent can switch with SEARCH_MODE=http.
"""
from __future__ import annotations

import csv
import json
import math
import re
from datetime import datetime, timedelta
from functools import lru_cache

from . import config
from .timeutil import parse_at

CATEGORIES = ["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]
SYNONYMS = {
    "dessert": "sweet sweets dessert desserts ice cream gelato kulfi waffle mithai cake pastry falooda sundae",
    "chai": "chai tea cutting kadak masala tapri",
    "cafe": "cafe coffee latte cappuccino espresso work laptop quiet brunch",
    "bakery": "bakery bread cake pastry cookie puff bun croissant",
    "beverages": "juice shake smoothie drink drinks cold beverage lassi mocktail",
    "quick_bites": "snack snacks quick bite fast food sandwich roll frankie vada pav chaat street",
    "restaurant": "dinner lunch meal restaurant biryani thali north indian",
    "bar": "bar beer drinks cocktail pub",
}


def haversine(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _f(x, default=None):
    try:
        return float(x) if x not in ("", None) else default
    except ValueError:
        return default


def _rows(name):
    with open(config.SEED_DIR / name, newline="", encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


class StubIndex:
    def __init__(self):
        self.m: dict[str, dict] = {}
        for r in _rows("merchants.csv"):
            r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
            r["rating"] = _f(r["rating"])
            r["avg_ticket_inr"] = int(_f(r["avg_ticket_inr"], 0) or 0) or None
            r["enrolled"] = r["enrolled"] == "True"
            r["lane_id"] = r["lane_id"] or None
            self.m[r["merchant_id"]] = r
        self.hours: dict[tuple[str, int], list[tuple[int, int]]] = {}
        for r in _rows("merchant_hours.csv"):
            self.hours.setdefault((r["merchant_id"], int(r["dow"])), []).append((int(r["open_min"]), int(r["close_min"])))
        self.busy: dict[tuple[str, str, int], float] = {
            (r["merchant_id"], r["weekday_type"], int(r["hour"])): float(r["busyness"]) for r in _rows("hourly_busyness.csv")}
        self.pairs: dict[tuple[str, str], dict] = {}
        for r in _rows("partner_pairs.csv"):
            self.pairs[(r["merchant_a"], r["merchant_b"])] = {
                k: float(r[k]) for k in ("match_score", "category_affinity", "hour_fit")}
        self.perk = {r["merchant_id"]: r["perk_text"] for r in _rows("perks.csv")}
        self.rules: dict[str, list[dict]] = {}
        for r in _rows("referral_rules.csv"):
            self.rules.setdefault(r["merchant_id"], []).append(
                {"rule_id": r["rule_id"], "rule_text": r["rule_text"], "rule_json": json.loads(r["rule_json"])})
        # tokens for keyword "semantic" match
        self.tokens = {mid: set(re.findall(r"[a-z]+", f"{r['name']} {r['cuisines']} {r['establishment']} "
                                                       f"{SYNONYMS.get(r['category'], '')}".lower()))
                       for mid, r in self.m.items()}

    # dow: 0 = Monday
    def is_open(self, mid: str, at: datetime, minute: int | None = None) -> bool:
        dow = at.weekday()
        mm = at.hour * 60 + at.minute if minute is None else minute
        for o, c in self.hours.get((mid, dow), ()):
            if o <= mm < c:
                return True
        for o, c in self.hours.get((mid, (dow - 1) % 7), ()):
            if c > 1440 and mm + 1440 < c:
                return True
        return False

    def closes_in(self, mid: str, at: datetime) -> int | None:
        """Minutes from `at` until the open interval containing `at` closes (None if closed / unknown)."""
        dow, mm = at.weekday(), at.hour * 60 + at.minute
        for o, c in self.hours.get((mid, dow), ()):
            if o <= mm < c:
                return c - mm
        for o, c in self.hours.get((mid, (dow - 1) % 7), ()):
            if c > 1440 and mm + 1440 < c:
                return c - 1440 - mm
        return None

    def busyness(self, mid: str, at: datetime):
        return self.busy.get((mid, "weekend" if at.weekday() >= 5 else "weekday", at.hour))

    def semantic(self, query: str, mid: str) -> float:
        q = set(re.findall(r"[a-z]+", query.lower())) - {"a", "the", "some", "something", "place", "to", "for", "and", "near", "me"}
        if not q:
            return 0.0
        hit = len(q & self.tokens[mid])
        return round(min(1.0, 0.25 + 0.75 * hit / len(q)) if hit else 0.1, 3)

    def merchant_public(self, mid: str) -> dict:
        r = self.m[mid]
        return {k: r[k] for k in ("merchant_id", "name", "category", "cuisines", "locality", "lat", "lon", "lane_id",
                                  "enrolled", "rating", "avg_ticket_inr")} | {"referral_rules": self.rules.get(mid, [])}

    def search(self, body: dict) -> dict:
        at = parse_at(body.get("at"))
        pid = body.get("paid_merchant_id")
        if pid and pid not in self.m:
            raise KeyError(f"unknown merchant {pid}")
        lat, lon = body.get("lat"), body.get("lon")
        if lat is None or lon is None:
            if not pid:
                raise ValueError("lat/lon or paid_merchant_id required")
            lat, lon = self.m[pid]["lat"], self.m[pid]["lon"]
        radius = min(int(body.get("radius_m") or 500), 2000)
        top_k = min(int(body.get("top_k") or 10), 50)
        query = (body.get("query") or "").strip()
        open_only = body.get("open_only", True) is not False
        cat = body.get("category")
        cats = set([cat] if isinstance(cat, str) else (cat or [])) | set(body.get("categories") or [])
        cats = cats or None
        enrolled_only = body.get("enrolled_only", True) is not False
        exclude = set(body.get("exclude_merchant_ids") or [])
        arrive = int(body.get("arrive_in_min") or 0)

        rules_applied: list[str] = []
        prule: dict = {}
        for rr in (self.rules.get(pid, []) if pid else []):
            prule.update(rr["rule_json"])
        paid = self.merchant_public(pid) if pid else None
        paid_busy = self.busyness(pid, at) if pid else None
        if paid:
            paid["busyness_now"] = paid_busy
        out_at = at.isoformat()
        if "active_hours" in prule and not (prule["active_hours"][0] <= at.hour < prule["active_hours"][1]):
            return {"results": [], "rules_applied": [f"paid merchant refers only {prule['active_hours'][0]}-{prule['active_hours'][1]}h -> paused"],
                    "paid_merchant": paid, "at": out_at, "referrals_paused": True}
        if "blocked_hours" in prule and prule["blocked_hours"][0] <= at.hour < prule["blocked_hours"][1]:
            return {"results": [], "rules_applied": ["paid merchant blocks referrals now -> paused"],
                    "paid_merchant": paid, "at": out_at, "referrals_paused": True}

        removed: dict[str, int] = {}
        hits = []
        for mid, r in self.m.items():
            if mid == pid or mid in exclude:
                continue
            d = haversine(lat, lon, r["lat"], r["lon"])
            if d > radius:
                continue
            if cats and r["category"] not in cats:
                continue
            if enrolled_only and not r["enrolled"]:
                continue
            if r["category"] in prule.get("block_categories", ()):
                removed["block_categories"] = removed.get("block_categories", 0) + 1; continue
            if "allow_categories" in prule and r["category"] not in prule["allow_categories"]:
                removed["allow_categories"] = removed.get("allow_categories", 0) + 1; continue
            if d > prule.get("max_distance_m", 1e9):
                removed["max_distance_m"] = removed.get("max_distance_m", 0) + 1; continue
            if "partner_open_after" in prule and not self.is_open(mid, at, prule["partner_open_after"] * 60):
                removed["partner_open_after"] = removed.get("partner_open_after", 0) + 1; continue
            arr = at + timedelta(minutes=d / 75 + arrive)
            acc = next((x["rule_json"]["accept_hours"] for x in self.rules.get(mid, []) if "accept_hours" in x["rule_json"]), None)
            if acc and not (acc[0] <= arr.hour < acc[1]):
                rules_applied.append(f"receiver rule ({mid}): accepts visitors only {acc[0]}-{acc[1]}h -> removed"); continue
            open_now = self.is_open(mid, at)
            open_arr = self.is_open(mid, arr) if arrive else open_now
            if open_only and not (open_now and open_arr):
                continue
            pair = self.pairs.get((pid, mid)) if pid else None
            busy = self.busyness(mid, at)
            if paid_busy is not None and busy is not None:
                fit_now = paid_busy * (1 - busy)
            elif pair:
                fit_now = pair["hour_fit"]
            elif busy is not None:
                fit_now = 0.5 * (1 - busy)
            else:
                fit_now = 0.25
            closeness = max(0.0, 1 - d / radius)
            blended = (0.30 * fit_now + 0.10 * (pair["hour_fit"] if pair else fit_now)
                       + 0.20 * (pair["match_score"] if pair else 0.25) + 0.20 * closeness
                       + 0.10 * (r["rating"] or 3.5) / 5 + 0.05 * r["enrolled"] + 0.05 * open_now)
            sem = self.semantic(query, mid) if query else None
            score = 0.65 * sem + 0.35 * blended if query else blended
            hit = {
                "merchant_id": mid, "name": r["name"], "category": r["category"], "cuisines": r["cuisines"],
                "locality": r["locality"], "lat": r["lat"], "lon": r["lon"],
                "distance_m": round(d, 1), "walk_min": round(d / 75, 1), "rating": r["rating"],
                "avg_ticket_inr": r["avg_ticket_inr"], "enrolled": r["enrolled"], "open_now": open_now,
                "busyness_now": busy, "perk_text": self.perk.get(mid),
                "match_score": pair["match_score"] if pair else None,
                "category_affinity": pair["category_affinity"] if pair else None,
                "hour_fit": pair["hour_fit"] if pair else None, "is_partner": bool(pair),
                "fit_now": round(fit_now, 4), "semantic": sem, "score": round(score, 4)}
            if arrive:
                hit.update(open_on_arrival=open_arr, busyness_on_arrival=self.busyness(mid, arr),
                           closes_in_min=self.closes_in(mid, arr))
            hits.append(hit)
        for k, n in removed.items():
            rules_applied.insert(0, f"paid merchant rule {k}={prule[k]} (removed {n})")
        if exclude:
            rules_applied.append("excluded on request: " + ", ".join(sorted(exclude)))
        hits.sort(key=lambda h: -h["score"])
        return {"results": hits[:top_k], "rules_applied": rules_applied[:10], "paid_merchant": paid,
                "at": out_at, "referrals_paused": False}

    def categories_next(self, mid: str, at: str | None = None, max_options: int = 3, arrive_in_min: int = 0) -> dict:
        """Mirrors GET /categories/next: prior-ordered chips that have an eligible partner now."""
        from .agent import LABELS, NEXT_PRIOR
        prior = NEXT_PRIOR.get(self.m[mid]["category"], {})
        r = self.search({"paid_merchant_id": mid, "at": at, "top_k": 50, "category": sorted(prior) or None,
                         "arrive_in_min": arrive_in_min})
        by_cat: dict[str, list[dict]] = {}
        for h in r["results"]:
            by_cat.setdefault(h["category"], []).append(h)
        opts = [{"category": c, "label": LABELS.get(c, c), "prior": p, "candidates": len(by_cat[c]),
                 "top_pick": {k: by_cat[c][0][k] for k in ("merchant_id", "name", "distance_m", "perk_text", "score")}}
                for c, p in sorted(prior.items(), key=lambda kv: -kv[1]) if by_cat.get(c)]
        return {"merchant_id": mid, "category": self.m[mid]["category"], "at": r["at"],
                "referrals_paused": r["referrals_paused"], "options": opts[:max_options],
                "rules_applied": r["rules_applied"]}


@lru_cache(maxsize=1)
def get_index() -> StubIndex:
    return StubIndex()

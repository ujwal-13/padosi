"""In-memory views of the seed CSVs (small: ~4k merchants, ~31k hour rows, ~12k pairs)."""
from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime
from functools import lru_cache

import config

# category -> next-category prior; copied from NEXT_PRIOR in padosi_seed/build_seed.py
NEXT_PRIOR = {
    "restaurant":  {"dessert": .45, "chai": .2, "cafe": .2, "beverages": .1, "bakery": .05},
    "quick_bites": {"dessert": .35, "chai": .3, "beverages": .25, "cafe": .1},
    "cafe":        {"dessert": .35, "bakery": .3, "restaurant": .2, "quick_bites": .15},
    "chai":        {"bakery": .4, "quick_bites": .35, "dessert": .25},
    "dessert":     {"cafe": .4, "chai": .3, "beverages": .3},
    "bakery":      {"chai": .45, "cafe": .35, "dessert": .2},
    "bar":         {"dessert": .5, "quick_bites": .5},
    "beverages":   {"quick_bites": .4, "dessert": .35, "bakery": .25},
}
# first perk per category from PERKS in build_seed.py (used city-wide for merchants without a seed perk)
DEFAULT_PERKS = {
    "dessert": ("Free extra topping", 12), "chai": ("Free bun maska with 2 chais", 10),
    "cafe": ("Free size upgrade", 20), "bakery": ("Free cookie on bills over Rs 200", 15),
    "restaurant": ("Free masala papad", 20), "quick_bites": ("Free extra dip", 8),
    "bar": ("Priority seating", 0), "beverages": ("Free size upgrade", 15),
}


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


FLOAT_COLS = {"lat", "lon", "avg_cost_for_two", "rating"}
INT_COLS = {"price_range", "votes", "avg_ticket_inr", "zomato_res_id"}


def _read(name: str) -> list[dict]:
    with open(config.SEED_DIR / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _num(v: str, kind):
    if v in ("", None):
        return None
    try:
        return kind(float(v)) if kind is int else kind(v)
    except ValueError:
        return None


def _merchant(row: dict) -> dict:
    m = {}
    for k, v in row.items():
        if k in FLOAT_COLS:
            m[k] = _num(v, float)
        elif k in INT_COLS:
            m[k] = _num(v, int)
        elif k == "enrolled":
            m[k] = v.strip().lower() == "true"
        else:
            m[k] = v if v != "" else None
    return m


class Seed:
    def __init__(self) -> None:
        self.merchants: dict[str, dict] = {r["merchant_id"]: _merchant(r) for r in _read("merchants.csv")}

        self.hours: dict[str, dict[int, list[tuple[int, int]]]] = defaultdict(lambda: defaultdict(list))
        for r in _read("merchant_hours.csv"):
            self.hours[r["merchant_id"]][int(r["dow"])].append((int(r["open_min"]), int(r["close_min"])))

        self.busy: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0] * 24)
        for r in _read("hourly_busyness.csv"):
            self.busy[(r["merchant_id"], r["weekday_type"])][int(r["hour"])] = float(r["busyness"])

        self.pairs: dict[tuple[str, str], dict] = {}
        for r in _read("partner_pairs.csv"):
            self.pairs[(r["merchant_a"], r["merchant_b"])] = {
                k: float(r[k]) for k in ("distance_m", "walk_min", "category_affinity", "hour_fit", "match_score")
            }

        self.perks: dict[str, list[dict]] = defaultdict(list)
        for r in _read("perks.csv"):
            self.perks[r["merchant_id"]].append({
                "perk_id": r["perk_id"], "perk_text": r["perk_text"],
                "est_cost_inr": _num(r["est_cost_inr"], int),
                "cost_share_of_ticket": _num(r["cost_share_of_ticket"], float),
            })

        self.rules: dict[str, list[dict]] = defaultdict(list)
        for r in _read("referral_rules.csv"):
            self.rules[r["merchant_id"]].append({
                "rule_id": r["rule_id"], "rule_text": r["rule_text"], "rule_json": json.loads(r["rule_json"] or "{}"),
            })

        import enrich  # fill locality / cuisines / rating / veg from raw_clean, with provenance
        self.enrich_stats = enrich.enrich(self)

        import demo_mulund  # Casserts M90001-M90007 (backend demo merchants)
        if demo_mulund.enabled():
            demo_mulund.merge(self)

        # provenance of per-merchant signals: "seed" (real seed rows) vs "category_profile"/"computed"/"default"
        self.busy_source: dict[str, str] = {k[0]: "seed" for k in self.busy}
        self.seed_enrolled: dict[str, bool] = {k: bool(m["enrolled"]) for k, m in self.merchants.items()}
        self.perk_default: set[str] = set()
        self._pair_cache: dict[tuple[str, str], dict | None] = {}
        self.citywide = config.CITYWIDE
        if self.citywide:
            self._citywide_fill()

    # ---- city-wide mode: every Mumbai merchant gets the lane-only signals --------------------
    def _citywide_fill(self) -> None:
        """Busyness from category curves, default category perks, network = every merchant.

        Category curves are the mean of the seed's lane-merchant curves (which build_seed.py generated as
        category curve x small jitter), so non-lane merchants get the same shapes without the jitter.
        """
        acc: dict[tuple[str, str], list[list[float]]] = defaultdict(list)
        for (mid, wt), curve in self.busy.items():
            if self.busy_source.get(mid) == "seed" and mid in self.merchants:
                acc[(self.merchants[mid]["category"], wt)].append(curve)
        self.category_curves: dict[tuple[str, str], list[float]] = {}
        for key, curves in acc.items():
            mean = [sum(c[h] for c in curves) / len(curves) for h in range(24)]
            peak = max(mean) or 1.0
            self.category_curves[key] = [round(v / peak, 4) for v in mean]
        for mid, m in self.merchants.items():
            if mid not in self.busy_source:
                for wt in ("weekday", "weekend"):
                    c = self.category_curves.get((m["category"], wt))
                    if c:
                        self.busy[(mid, wt)] = list(c)
                if (mid, "weekday") in self.busy:
                    self.busy_source[mid] = "category_profile"
            if not self.perks.get(mid) and m["category"] in DEFAULT_PERKS:
                text, cost = DEFAULT_PERKS[m["category"]]
                t = m.get("avg_ticket_inr") or 0
                self.perks[mid].append({"perk_id": f"PDEF-{m['category']}", "perk_text": text, "est_cost_inr": cost,
                                        "cost_share_of_ticket": round(cost / t, 3) if t else None, "default": True})
                self.perk_default.add(mid)

    def in_network(self, mid: str) -> bool:
        return True if self.citywide else self.seed_enrolled.get(mid, False)

    def pair(self, a: str | None, b: str) -> dict | None:
        """Partner pair a -> b: seed row if present, else (city-wide) computed with build_seed.py's formula."""
        if not a:
            return None
        p = self.pairs.get((a, b))
        if p is not None:
            return dict(p, source="seed")
        if not self.citywide:
            return None
        key = (a, b)
        if key not in self._pair_cache:
            self._pair_cache[key] = self._compute_pair(a, b)
        return self._pair_cache[key]

    def _compute_pair(self, a: str, b: str) -> dict | None:
        ma, mb = self.merchants.get(a), self.merchants.get(b)
        if not ma or not mb:
            return None
        d = _haversine(ma["lat"], ma["lon"], mb["lat"], mb["lon"])
        if d <= 0 or d > 500:
            return None
        aff = NEXT_PRIOR.get(ma["category"], {}).get(mb["category"], 0.0)
        ca, cb = self.busy.get((a, "weekday")), self.busy.get((b, "weekday"))
        if ca and cb and max(ca) > 0 and max(cb) > 0:
            pa, pb = max(ca), max(cb)
            fit = sum((ca[h] / pa) * (1 - cb[(h + 1) % 24] / pb) for h in range(24)) / 24  # A busy at h, B quiet at h+1
        else:
            fit = 0.0
        score = min(0.35 * aff / 0.5 + 0.35 * fit / 0.5 + 0.30 * math.exp(-d / 300), 1.5)
        return {"distance_m": round(d, 1), "walk_min": round(d / 75, 1), "category_affinity": round(aff, 3),
                "hour_fit": round(fit, 4), "match_score": round(score, 4), "source": "computed"}

    # ---- time helpers -------------------------------------------------
    def is_open(self, mid: str, dow: int, minute: int) -> bool | None:
        """Open at (dow, minute-of-day)? None if we have no hours for the merchant."""
        h = self.hours.get(mid)
        if not h:
            return None
        for o, c in h.get(dow, ()):
            if o <= minute < c:
                return True
        for o, c in h.get((dow - 1) % 7, ()):  # yesterday's interval running past midnight
            if c > 1440 and minute < c - 1440:
                return True
        return False

    def closes_in_min(self, mid: str, at: datetime) -> int | None:
        """Minutes from `at` until the open interval containing it ends; None if closed or unknown."""
        h = self.hours.get(mid)
        if not h:
            return None
        dow, minute = at.weekday(), at.hour * 60 + at.minute
        ends = [c - minute for o, c in h.get(dow, ()) if o <= minute < c]
        ends += [c - 1440 - minute for o, c in h.get((dow - 1) % 7, ()) if c > 1440 and minute < c - 1440]
        return int(max(ends)) if ends else None

    def is_open_at(self, mid: str, at: datetime) -> bool | None:
        return self.is_open(mid, at.weekday(), at.hour * 60 + at.minute)

    def busyness(self, mid: str, at: datetime) -> float | None:
        wt = "weekend" if at.weekday() >= 5 else "weekday"
        key = (mid, wt)
        if key not in self.busy:
            return None
        return round(self.busy[key][at.hour], 3)

    def perk_text(self, mid: str) -> str | None:
        p = self.perks.get(mid)
        return p[0]["perk_text"] if p else None

    def merged_rule(self, mid: str) -> dict:
        out: dict = {}
        for r in self.rules.get(mid, ()):
            out.update(r["rule_json"])
        return out


@lru_cache(maxsize=1)
def seed() -> Seed:
    return Seed()


# ---- review snippets for richer embedding text ------------------------
_norm = re.compile(r"[^a-z0-9 ]+")


def _key(s: str) -> str:
    return " ".join(_norm.sub(" ", (s or "").lower()).split())


def review_snippets(merchants: dict[str, dict], per_merchant: int = 2, max_chars: int = 220) -> dict[str, list[str]]:
    """Join gmaps reviews by normalized name, only where the review's address/area mentions the merchant locality."""
    path = config.RAW_DIR / "gmaps_reviews_mumbai_reviews.csv"
    if not path.exists():
        return {}
    by_name: dict[str, list[dict]] = defaultdict(list)
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            name = (r.get("Restaurant Name") or "").split("|")[0]
            text = (r.get("Review Text") or "").strip()
            if text:
                by_name[_key(name)].append(r)
    out: dict[str, list[str]] = {}
    for mid, m in merchants.items():
        rows = by_name.get(_key(m["name"]))
        if not rows:
            continue
        loc_words = [w for w in _key(m.get("locality") or "").split() if w not in {"west", "east", "mumbai"}]
        hits = []
        for r in rows:
            place = _key(f'{r.get("Restaurant Name", "")} {r.get("Address", "")} {r.get("Station Area", "")}')
            if loc_words and all(w in place for w in loc_words):
                t = " ".join(r["Review Text"].split())
                hits.append(t[:max_chars].rsplit(" ", 1)[0] + ("…" if len(t) > max_chars else ""))
            if len(hits) >= per_merchant:
                break
        if hits:
            out[mid] = hits
    return out

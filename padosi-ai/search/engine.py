"""search_nearby: Qdrant geo_radius (+ vector) retrieval, enrichment from seed data, rules, blended ranking."""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from qdrant_client import models

import config
import data
from embed import get_embedder
from qdrant_store import client, point_id

CATEGORIES = ["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]
RESULT_FIELDS = ["merchant_id", "name", "category", "cuisines", "locality", "lat", "lon", "veg"]
PAID_FIELDS = ["merchant_id", "name", "category", "cuisines", "locality", "lat", "lon", "lane_id",
               "enrolled", "rating", "avg_ticket_inr"]

_qc = None


def qc():
    global _qc
    if _qc is None:
        _qc = client()
    return _qc


class UnknownMerchant(KeyError):
    pass


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def parse_at(at: str | datetime | None) -> datetime:
    if at is None or at == "":
        return datetime.now(config.IST)
    dt = at if isinstance(at, datetime) else datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.IST)
    return dt.astimezone(config.IST)


def _hour_label(h: int) -> str:
    return f"{h:02d}:00"


KNOWN_RULE_KEYS = {"block_categories", "allow_categories", "max_distance_m", "partner_open_after",
                   "active_hours", "blocked_hours", "accept_hours"}
LABELS = {"restaurant": "Restaurant", "quick_bites": "Quick bites", "cafe": "Cafe", "chai": "Chai",
          "dessert": "Dessert", "bakery": "Bakery", "bar": "Bar", "beverages": "Juice & shakes"}
NEXT_PRIOR = data.NEXT_PRIOR  # category -> next-category prior (from build_seed.py)


def fit_now(origin_busy: float | None, hit: dict) -> float:
    """Origin busy now x partner quiet now; falls back to the pair's hour_fit, then partner quietness."""
    b = hit["busyness_now"]
    if origin_busy is not None and b is not None:
        return origin_busy * (1.0 - b)
    if hit["hour_fit"] is not None:
        return hit["hour_fit"]
    if b is not None:
        return 0.5 * (1.0 - b)
    return 0.25


def blended(hit: dict, radius_m: float) -> float:
    fn = hit["fit_now"]
    hf = hit["hour_fit"] if hit["hour_fit"] is not None else fn
    ms = min(hit["match_score"], 1.0) if hit["match_score"] is not None else 0.25
    # next-category affinity (0..0.45 in the seed's NEXT_PRIOR) normalised to 0..1; neutral 0.5 without a paid merchant
    aff = min(hit["category_affinity"] / 0.45, 1.0) if hit["category_affinity"] is not None else 0.5
    closeness = max(0.0, 1.0 - hit["distance_m"] / max(radius_m, 1.0))
    rating = (hit["rating"] or 3.5) / 5.0
    b = (0.30 * fn + 0.05 * hf + 0.15 * aff + 0.10 * ms + 0.20 * closeness + 0.10 * rating
         + 0.05 * (1.0 if hit["enrolled"] else 0.0) + 0.05 * (1.0 if hit["open_now"] else 0.0))
    # off-pattern penalty: not a plausible next step after the paid merchant's category (incl. same category)
    return b * 0.75 if hit["category_affinity"] == 0 else b


def search_nearby(lat: float | None = None, lon: float | None = None, paid_merchant_id: str | None = None,
                  query: str = "", radius_m: float = 500, top_k: int = 10, at=None, open_only: bool = True,
                  category: str | list[str] | None = None, categories: list[str] | None = None,
                  enrolled_only: bool = True, exclude_merchant_ids: list[str] | None = None,
                  arrive_in_min: int = 0) -> dict:
    s = data.seed()
    now = parse_at(at)
    query = (query or "").strip()
    radius_m = float(min(max(radius_m or 500, 50), 2000))
    top_k = int(min(max(top_k or 10, 1), 50))
    rules_applied: list[str] = []

    paid = None
    rule: dict = {}
    if paid_merchant_id:
        pm = s.merchants.get(paid_merchant_id)
        if pm is None:
            raise UnknownMerchant(paid_merchant_id)
        paid = {k: pm.get(k) for k in PAID_FIELDS}
        paid["busyness_now"] = s.busyness(paid_merchant_id, now)
        paid["seed_enrolled"] = paid["enrolled"]
        paid["enrolled"] = s.in_network(paid_merchant_id)
        paid["referral_rules"] = s.rules.get(paid_merchant_id, [])
        rule = s.merged_rule(paid_merchant_id)
        if lat is None or lon is None:
            lat, lon = pm["lat"], pm["lon"]
    if lat is None or lon is None:
        raise ValueError("lat/lon required when paid_merchant_id is not given")

    out = {"results": [], "rules_applied": rules_applied, "paid_merchant": paid,
           "at": now.isoformat(timespec="seconds"), "referrals_paused": False}

    rid = lambda key: next((r["rule_id"] for r in (paid or {}).get("referral_rules", []) if key in r["rule_json"]), "?")
    rtxt = lambda key: next((r["rule_text"] for r in (paid or {}).get("referral_rules", []) if key in r["rule_json"]), "")

    # ---- paid merchant's own rules --------------------------------------------------------
    for k in sorted(set(rule) - KNOWN_RULE_KEYS):
        rules_applied.append(f'paid merchant rule {rid(k)}: "{rtxt(k)}" -> unknown rule key {k} ignored')
    if "blocked_hours" in rule:
        a, b = rule["blocked_hours"]
        if a <= now.hour < b:
            rules_applied.append(f'paid merchant rule {rid("blocked_hours")}: "{rtxt("blocked_hours")}" -> '
                                 f"no referrals {_hour_label(a)}-{_hour_label(b)}; paused at {now:%H:%M}")
            out["referrals_paused"] = True
            return out
    if "active_hours" in rule:
        a, b = rule["active_hours"]
        if not (a <= now.hour < b):
            rules_applied.append(f'paid merchant rule {rid("active_hours")}: "{rtxt("active_hours")}" -> '
                                 f"referrals only {_hour_label(a)}-{_hour_label(b)}; paused at {now:%H:%M}")
            out["referrals_paused"] = True
            return out
        rules_applied.append(f'paid merchant rule {rid("active_hours")}: "{rtxt("active_hours")}" -> active now')
    eff_radius = radius_m
    if "max_distance_m" in rule and rule["max_distance_m"] < radius_m:
        eff_radius = float(rule["max_distance_m"])
        rules_applied.append(f'paid merchant rule {rid("max_distance_m")}: "{rtxt("max_distance_m")}" -> '
                             f"radius {radius_m:.0f} m -> {eff_radius:.0f} m")

    # ---- Qdrant filter: geo + exclusions + category constraints ---------------------------
    must = [models.FieldCondition(key="location", geo_radius=models.GeoRadius(
        center=models.GeoPoint(lat=lat, lon=lon), radius=eff_radius))]
    must_not: list = []
    excl = [m for m in ([paid_merchant_id] if paid_merchant_id else []) + list(exclude_merchant_ids or [])
            if m in s.merchants]
    if excl:
        must_not.append(models.HasIdCondition(has_id=[point_id(m) for m in excl]))
    if exclude_merchant_ids:
        rules_applied.append(f"excluded on request: {', '.join(exclude_merchant_ids)}")
    wanted = ([category] if isinstance(category, str) else list(category or [])) + list(categories or [])
    allowed = set(wanted) if wanted else set(CATEGORIES)
    if "allow_categories" in rule:
        allowed &= set(rule["allow_categories"])
        rules_applied.append(f'paid merchant rule {rid("allow_categories")}: "{rtxt("allow_categories")}" -> '
                             f"only {', '.join(rule['allow_categories'])}")
    if "block_categories" in rule:
        allowed -= set(rule["block_categories"])
        rules_applied.append(f'paid merchant rule {rid("block_categories")}: "{rtxt("block_categories")}" -> '
                             f"blocked {', '.join(rule['block_categories'])}")
    if allowed != set(CATEGORIES):
        if not allowed:
            rules_applied.append(f"no category left after rules (requested: {', '.join(wanted) or 'any'})")
            return out
        must.append(models.FieldCondition(key="category", match=models.MatchAny(any=sorted(allowed))))
    if enrolled_only and not s.citywide:  # city-wide: every merchant is in the network
        must.append(models.FieldCondition(key="enrolled", match=models.MatchValue(value=True)))
    flt = models.Filter(must=must, must_not=must_not)

    # ---- retrieve every candidate in the radius (a 2 km circle holds a few hundred at most) --
    sem: dict[str, float] = {}
    if query:
        qv = get_embedder().embed_query(query)
        pts = qc().query_points(config.COLLECTION, query=qv, query_filter=flt, limit=1000,
                                with_payload=True).points
        for p in pts:
            sem[p.payload["merchant_id"]] = max(0.0, float(p.score))
    else:
        pts, _ = qc().scroll(config.COLLECTION, scroll_filter=flt, limit=2000, with_payload=True, with_vectors=False)

    # ---- enrich + per-hit rules ------------------------------------------------------------
    arrive_in_min = int(min(max(arrive_in_min or 0, 0), 240))
    dropped_closed = dropped_open_after = dropped_arrival = 0
    dropped_accept: list[str] = []
    hits = []
    for p in pts:
        pl = p.payload
        mid = pl["merchant_id"]
        d = haversine_m(lat, lon, pl["lat"], pl["lon"])
        open_now = s.is_open_at(mid, now)
        if open_only and not open_now:
            dropped_closed += 1
            continue
        walk = d / config.WALK_M_PER_MIN
        arr = now + timedelta(minutes=walk + arrive_in_min)
        open_arr = s.is_open_at(mid, arr)
        if open_only and arrive_in_min > 0 and not open_arr:
            dropped_arrival += 1
            continue
        if "partner_open_after" in rule:
            h = int(rule["partner_open_after"])
            if not s.is_open(mid, now.weekday(), h * 60):
                dropped_open_after += 1
                continue
        recv = s.merged_rule(mid)
        if "accept_hours" in recv:
            a, b = recv["accept_hours"]
            arrive = arr.hour + arr.minute / 60.0 if arrive_in_min > 0 else now.hour + (now.minute + walk) / 60.0
            if not (a <= arrive < b):
                rr = next(r for r in s.rules[mid] if "accept_hours" in r["rule_json"])
                dropped_accept.append(f"{rr['rule_id']} ({mid} {pl['name']})")
                continue
        pair = s.pair(paid_merchant_id, mid)
        hit = {k: pl.get(k) for k in RESULT_FIELDS}
        hit.update({
            "distance_m": round(d, 1),
            "walk_min": round(d / config.WALK_M_PER_MIN, 1),
            "rating": pl.get("rating"),
            "avg_ticket_inr": pl.get("avg_ticket_inr"),
            "enrolled": s.in_network(mid),
            "seed_enrolled": s.seed_enrolled.get(mid, False),
            "open_now": open_now,
            "busyness_now": s.busyness(mid, now),
            "perk_text": s.perk_text(mid),
            "match_score": pair["match_score"] if pair else None,
            "category_affinity": pair["category_affinity"] if pair else None,
            "hour_fit": pair["hour_fit"] if pair else None,
            "is_partner": pair is not None,
            "pair_source": pair["source"] if pair else None,
            "busyness_source": s.busy_source.get(mid),
            "perk_is_default": mid in s.perk_default,
            "fit_now": None,
            "arrival_at": arr.isoformat(timespec="seconds"),
            "open_on_arrival": open_arr,
            "busyness_on_arrival": s.busyness(mid, arr),
            "closes_in_min": s.closes_in_min(mid, arr),
            "semantic": round(sem[mid], 4) if query else None,
        })
        basis = dict(hit, busyness_now=hit["busyness_on_arrival"]) if arrive_in_min > 0 else hit
        hit["fit_now"] = round(fit_now(paid["busyness_now"] if paid else None, basis), 4)
        b = blended(hit, eff_radius)
        hit["score"] = round(0.65 * hit["semantic"] + 0.35 * b if query else b, 4)
        hits.append(hit)

    if dropped_closed:
        rules_applied.append(f"open_only: removed {dropped_closed} closed at {now:%a %H:%M}")
    if dropped_arrival:
        rules_applied.append(f"open_only: removed {dropped_arrival} closed on arrival (+{arrive_in_min} min)")
    if dropped_open_after:
        h = int(rule["partner_open_after"])
        rules_applied.append(f'paid merchant rule {rid("partner_open_after")}: "{rtxt("partner_open_after")}" -> '
                             f"removed {dropped_open_after} not open at {_hour_label(h)}")
    for x in dropped_accept:
        rules_applied.append(f"receiver rule {x}: accepts visitors only in its hours -> removed")

    hits.sort(key=lambda h: h["score"], reverse=True)
    out["results"] = hits[:top_k]
    return out


def merchant_detail(merchant_id: str, at=None) -> dict:
    s = data.seed()
    m = s.merchants.get(merchant_id)
    if m is None:
        raise UnknownMerchant(merchant_id)
    hours = [{"dow": d, "open_min": o, "close_min": c}
             for d, iv in sorted(s.hours.get(merchant_id, {}).items()) for o, c in iv]
    return {"merchant": {k: v for k, v in m.items()}, "hours": hours, "perks": s.perks.get(merchant_id, []),
            "referral_rules": s.rules.get(merchant_id, []), "open_now": s.is_open_at(merchant_id, parse_at(at)),
            "in_network": s.in_network(merchant_id), "busyness_source": s.busy_source.get(merchant_id)}


def next_categories(merchant_id: str, at=None, lat: float | None = None, lon: float | None = None,
                    radius_m: float = 500, max_options: int = 3, arrive_in_min: int = 0) -> dict:
    """Chips. Tier 1: prior categories within radius. Tier 2 (none found): prior categories within 2x radius
    (max 1000 m), chip carries `radius_m`. Tier 3: any category except the paid merchant's own, `off_pattern`."""
    s = data.seed()
    m = s.merchants.get(merchant_id)
    if m is None:
        raise UnknownMerchant(merchant_id)
    prior = NEXT_PRIOR.get(m["category"], {})
    fields = ("merchant_id", "name", "distance_m", "perk_text", "score",
              "open_on_arrival", "busyness_on_arrival", "closes_in_min")

    def run(cats, rad):
        r = search_nearby(lat=lat, lon=lon, paid_merchant_id=merchant_id, radius_m=rad, top_k=50, at=at,
                          category=cats or None, enrolled_only=True, open_only=True, arrive_in_min=arrive_in_min)
        by_cat: dict[str, list[dict]] = {}
        for h in r["results"]:  # already score-sorted
            by_cat.setdefault(h["category"], []).append(h)
        return r, by_cat

    def chips(by_cat, order, rad, off_pattern):
        out = []
        for c in order:
            hs = by_cat.get(c)
            if hs:
                out.append({"category": c, "label": LABELS.get(c, c), "prior": prior.get(c, 0.0),
                            "candidates": len(hs), "radius_m": int(rad), "off_pattern": off_pattern,
                            "top_pick": {k: hs[0][k] for k in fields}})
        return out

    order = [c for c, _ in sorted(prior.items(), key=lambda kv: -kv[1])]
    wide = min(max(radius_m * 2, radius_m), 1000)
    # tier 1 and the tier-2 widened search run in parallel: one Qdrant round trip of latency instead of two
    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(run, sorted(prior), radius_m)
        f2 = ex.submit(run, sorted(prior), wide) if prior and wide > radius_m else None
        r, by_cat = f1.result()
        wide_res = f2.result() if f2 else None
    options = chips(by_cat, order, radius_m, False)
    if not options and not r["referrals_paused"] and prior:
        if wide_res:
            r2, by2 = wide_res
            options = chips(by2, order, wide, False)
            if options:
                r = r2
                r["rules_applied"].append(f"no next-step category within {int(radius_m)} m; widened to {int(wide)} m")
        if not options:
            others = [c for c in CATEGORIES if c != m["category"]]
            r3, by3 = run(others, radius_m)
            best = sorted(by3, key=lambda c: -by3[c][0]["score"])
            options = chips(by3, best, radius_m, True)
            if options:
                r = r3
                r["rules_applied"].append("no usual next-step category nearby; offering other categories (off_pattern)")
    return {"merchant_id": merchant_id, "category": m["category"], "at": r["at"],
            "referrals_paused": r["referrals_paused"], "options": options[:max_options],
            "rules_applied": [x for x in r["rules_applied"] if not x.startswith("open_only")]}

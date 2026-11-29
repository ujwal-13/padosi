"""Fill gaps in merchants.csv from the dataset's other raw files (raw_clean/), with provenance.

Gaps in the seed: ~1,450 OSM-only merchants have no locality, ~1,060 no cuisines, ~1,880 no rating.
  1. Zomato Mumbai (13.8k rows, no coordinates) + Swiggy Mumbai (1.3k): joined by normalised name, accepted only
     when the row's area mentions the merchant's locality, or the name is unique on BOTH sides (no chains).
     Fills cuisines / rating / establishment when missing; Swiggy also gives a `veg` flag.
  2. Locality still missing -> locality of the nearest merchant that has one (<= 800 m).
Never overwrites a value that is already in merchants.csv. `enriched` lists what was filled and from where.
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict

import config

STOP = {"west", "east", "mumbai", "road", "the", "nagar"}


def _num(v):
    try:
        x = float(v)
        return x if 0 < x <= 5 else None
    except (TypeError, ValueError):
        return None


def _rows(name: str) -> list[dict]:
    p = config.RAW_DIR / name
    if not p.exists():
        return []
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def enrich(seed) -> Counter:
    from data import _haversine, _key

    ms = seed.merchants
    stats: Counter = Counter()
    by_name: dict[str, list[str]] = defaultdict(list)
    for mid, m in ms.items():
        by_name[_key(m["name"])].append(mid)

    def note(m, field, src):
        m.setdefault("enriched", []).append(f"{field}:{src}")
        stats[f"{field}:{src}"] += 1

    known = [(m["lat"], m["lon"], m["locality"]) for m in ms.values() if m.get("locality")]

    def nearest_locality(m, max_m: float) -> str | None:
        best, bd = None, max_m + 1
        box = max_m / 111000 + 0.001
        for la, lo, loc in known:
            if abs(la - m["lat"]) > box or abs(lo - m["lon"]) > box:
                continue
            d = _haversine(m["lat"], m["lon"], la, lo)
            if d < bd:
                best, bd = loc, d
        return best

    def words(x: str) -> set[str]:
        return {w for w in _key(x).split() if w not in STOP and len(w) > 2}

    def accept(cands: list[str], area: str, name_count_src: int) -> list[str]:
        aw = words(area)
        # the row's area must agree with where the merchant actually is: its own locality, or (OSM rows without
        # one) the locality of the nearest known merchant within 1.5 km. Rejects chains and same-name shops.
        good = []
        for mid in cands:
            loc = ms[mid].get("locality") or (nearest_locality(ms[mid], 1500) if name_count_src == 1 else None)
            if loc and words(loc) & aw:
                good.append(mid)
        return good

    # ---- 1a. Zomato Mumbai -----------------------------------------------------------------
    zo = _rows("zomato_mumbai.csv")
    zcount = Counter(_key(r["NAME"]) for r in zo)
    for r in zo:
        k = _key(r["NAME"])
        for mid in accept(by_name.get(k, []), r.get("REGION", ""), zcount[k]):
            m = ms[mid]
            if not m.get("cuisines") and r.get("CUSINE_CATEGORY"):
                m["cuisines"] = r["CUSINE_CATEGORY"].replace(",", ", ")
                note(m, "cuisines", "zomato_mumbai")
            if m.get("rating") is None and _num(r.get("RATING")):
                m["rating"] = _num(r["RATING"])
                note(m, "rating", "zomato_mumbai")
            if not m.get("establishment") and r.get("CUSINE TYPE"):
                m["establishment"] = r["CUSINE TYPE"]
                note(m, "establishment", "zomato_mumbai")
            if not m.get("locality") and r.get("REGION") and zcount[k] == 1:
                m["locality"] = r["REGION"].split("--")[-1].strip()
                note(m, "locality", "zomato_mumbai")

    # ---- 1b. Swiggy Mumbai -----------------------------------------------------------------
    sw = _rows("swiggy_mumbai.csv")
    scount = Counter(_key(r["name"]) for r in sw)
    for r in sw:
        k = _key(r["name"])
        for mid in accept(by_name.get(k, []), f'{r.get("area", "")} {r.get("locality", "")}', scount[k]):
            m = ms[mid]
            if r.get("veg") in ("True", "False") and m.get("veg") is None:
                m["veg"] = r["veg"] == "True"
                note(m, "veg", "swiggy")
            if not m.get("cuisines") and r.get("cuisines"):
                m["cuisines"] = r["cuisines"]
                note(m, "cuisines", "swiggy")
            if m.get("rating") is None and _num(r.get("avgRating")):
                m["rating"] = _num(r["avgRating"])
                note(m, "rating", "swiggy")

    # ---- 2. nearest-neighbour locality -------------------------------------------------------
    known[:] = [(m["lat"], m["lon"], m["locality"]) for m in ms.values()
                if m.get("locality") and "locality:nearest_merchant" not in m.get("enriched", [])]
    for mid, m in ms.items():
        if m.get("locality"):
            continue
        best = nearest_locality(m, 800)
        if best:
            m["locality"] = best
            note(m, "locality", "nearest_merchant")
        else:
            stats["locality:still_missing"] += 1
    return stats


if __name__ == "__main__":
    import data

    s = data.seed()
    print(dict(s.enrich_stats))
    ms = s.merchants.values()
    print("still missing -> cuisines:", sum(not m.get("cuisines") for m in ms),
          "rating:", sum(m.get("rating") is None for m in ms), "locality:", sum(not m.get("locality") for m in ms))

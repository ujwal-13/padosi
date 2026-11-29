"""Invariant audit: hit /search for many paid merchants x times and check every result against the rules.

    python audit_invariants.py [base_url] [--n 300]

Checks per result (independently recomputed from the seed CSVs, not trusting the service):
  paid merchant excluded · within radius (haversine) · open at `at` (open_only) · open on arrival (arrive_in_min>0)
  · paid merchant's block/allow categories · max_distance_m · partner_open_after · active/blocked_hours -> paused
  · receiver accept_hours at arrival · requested category honoured · exclude_merchant_ids honoured · sorted by score.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from collections import Counter
from datetime import timedelta

import httpx

import data
import engine

ap = argparse.ArgumentParser()
ap.add_argument("base", nargs="?", default="http://localhost:8001")
ap.add_argument("--n", type=int, default=300)
args = ap.parse_args()

s = data.seed()
rng = random.Random(7)
c = httpx.Client(base_url=args.base, timeout=60)

with_rules = sorted(s.rules)  # every merchant that has a referral rule
lane = sorted(m for m, v in s.merchants.items() if v.get("lane_id") not in (None, "none"))
other = sorted(m for m, v in s.merchants.items() if v.get("lane_id") in (None, "none"))
paid_pool = with_rules + rng.sample(lane, 60) + rng.sample(other, max(0, args.n - len(with_rules) - 60))
hours = [8, 11, 13, 16, 19, 21, 22, 23]
cats = [None, None, "dessert", "chai", "cafe", "restaurant", "bar"]

viol: list[str] = []
stats = Counter()
lat_ms: list[float] = []
for i, pm in enumerate(paid_pool):
    day = rng.choice([30, 29])  # Mon 30 Nov / Sun 29 Nov 2026
    at = f"2026-11-{day}T{rng.choice(hours):02d}:{rng.choice([0, 20, 40]):02d}:00+05:30"
    body = {"paid_merchant_id": pm, "at": at, "top_k": 10, "arrive_in_min": rng.choice([0, 0, 15])}
    cat = rng.choice(cats)
    if cat:
        body["category"] = cat
    t0 = time.time()
    r = c.post("/search", json=body)
    lat_ms.append((time.time() - t0) * 1000)
    if r.status_code != 200:
        viol.append(f"{pm} {at}: HTTP {r.status_code} {r.text[:120]}")
        continue
    j = r.json()
    stats["requests"] += 1
    now = engine.parse_at(at)
    rule = s.merged_rule(pm)
    p = s.merchants[pm]
    res = j["results"]
    stats["results"] += len(res)
    stats["empty"] += not res
    if "active_hours" in rule and not (rule["active_hours"][0] <= now.hour < rule["active_hours"][1]):
        stats["paused_checks"] += 1
        if res or not j["referrals_paused"]:
            viol.append(f"{pm} {at}: active_hours {rule['active_hours']} should pause, got {len(res)} results")
        continue
    if j["referrals_paused"]:
        viol.append(f"{pm} {at}: paused without an active/blocked_hours reason: {j['rules_applied']}")
    radius = min(500, rule.get("max_distance_m", 500))
    scores = [x["score"] for x in res]
    if scores != sorted(scores, reverse=True):
        viol.append(f"{pm} {at}: not sorted by score")
    for x in res:
        mid, tag = x["merchant_id"], f"{pm}->{x['merchant_id']} {at}"
        d = data._haversine(p["lat"], p["lon"], s.merchants[mid]["lat"], s.merchants[mid]["lon"])
        checks = {
            "paid merchant returned": mid == pm,
            f"outside radius {radius} m (d={d:.0f})": d > radius + 1,
            "closed at `at`": s.is_open_at(mid, now) is not True,
            "category not requested": bool(cat) and x["category"] != cat,
            "blocked category": x["category"] in rule.get("block_categories", ()),
            "not in allow_categories": "allow_categories" in rule and x["category"] not in rule["allow_categories"],
            "partner_open_after violated": "partner_open_after" in rule
                                           and not s.is_open(mid, now.weekday(), int(rule["partner_open_after"]) * 60),
            "distance_m mismatch": abs(x["distance_m"] - d) > 1.0,
        }
        arr = now + timedelta(minutes=d / 75 + body["arrive_in_min"])
        if body["arrive_in_min"] > 0:
            checks["closed on arrival"] = s.is_open_at(mid, arr) is not True
        recv = s.merged_rule(mid)
        if "accept_hours" in recv:
            h = arr.hour + arr.minute / 60 if body["arrive_in_min"] > 0 else now.hour + (now.minute + d / 75) / 60
            checks["receiver accept_hours violated"] = not (recv["accept_hours"][0] <= h < recv["accept_hours"][1])
        for name, bad in checks.items():
            stats["checks"] += 1
            if bad:
                viol.append(f"{tag}: {name}")
    if (i + 1) % 50 == 0:
        print(f"  {i + 1}/{len(paid_pool)} requests, {len(viol)} violations so far", flush=True)

# exclude_merchant_ids round-trip on a few lane merchants
for pm in rng.sample(lane, 20):
    j = c.post("/search", json={"paid_merchant_id": pm, "at": "2026-11-30T19:30:00+05:30"}).json()
    if not j["results"]:
        continue
    ex = j["results"][0]["merchant_id"]
    j2 = c.post("/search", json={"paid_merchant_id": pm, "at": "2026-11-30T19:30:00+05:30",
                                 "exclude_merchant_ids": [ex]}).json()
    stats["exclude_checks"] += 1
    if any(x["merchant_id"] == ex for x in j2["results"]):
        viol.append(f"{pm}: exclude_merchant_ids ignored for {ex}")

lat_ms.sort()
print(f"\nrequests={stats['requests']} (rule merchants={len(with_rules)}, lane={60}, city-wide={len(paid_pool) - len(with_rules) - 60})"
      f" results={stats['results']} empty={stats['empty']} checks={stats['checks']}"
      f" paused_checks={stats['paused_checks']} exclude_checks={stats['exclude_checks']}")
print(f"latency p50={lat_ms[len(lat_ms) // 2]:.0f} ms p95={lat_ms[int(len(lat_ms) * 0.95)]:.0f} ms")
print(f"VIOLATIONS: {len(viol)}")
for v in viol[:40]:
    print("  -", v)
sys.exit(1 if viol else 0)

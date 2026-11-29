"""Smoke test against a running service (default http://localhost:8001).

    python smoke_test.py [base_url]
"""
import json
import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8001"
PAID = "M00096"  # The Bandra Project by PizzaExpress, bandra_west lane, enrolled
AT = "2026-11-29T19:30:00+05:30"  # Sunday evening

c = httpx.Client(base_url=BASE, timeout=60)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


h = c.get("/health").json()
check(h["status"] == "ok" and h["points"] >= 4062, f"health: {h}")

m = c.get(f"/merchant/{PAID}").json()
check(m["merchant"]["lane_id"] == "bandra_west", f"merchant {PAID} = {m['merchant']['name']} ({m['merchant']['category']})")
check(c.get("/merchant/M99999").status_code == 404, "unknown merchant -> 404")

r = c.post("/search", json={"paid_merchant_id": PAID, "at": AT, "top_k": 5}).json()
res = r["results"]
check(len(res) > 0, f"/search (no query) returned {len(res)} results; rules_applied={r['rules_applied']}")
check(all(x["merchant_id"] != PAID for x in res), "paid merchant excluded")
check(all(x["distance_m"] <= 500 for x in res), "all within 500 m")
check(all(x["open_now"] is not False for x in res), "all open now")
check(res == sorted(res, key=lambda x: -x["score"]), "sorted by score")
for x in res:
    print(f"   {x['score']:.3f} {x['name'][:28]:28} {x['category']:11} {x['distance_m']:6.0f} m  "
          f"busy={x['busyness_now']} match={x['match_score']} perk={x['perk_text']}")

pm = m["merchant"]
r2 = c.post("/search", json={"lat": pm["lat"], "lon": pm["lon"], "paid_merchant_id": PAID,
                             "query": "something sweet, dessert or ice cream", "at": AT, "top_k": 5}).json()
check(len(r2["results"]) > 0, "/search with query returned results")
for x in r2["results"]:
    print(f"   {x['score']:.3f} sem={x['semantic']:.3f} {x['name'][:28]:28} {x['category']:11} {x['distance_m']:6.0f} m")

ts = c.get("/tool-schema").json()
check(ts["function"]["name"] == "search_nearby" and "lat" in ts["function"]["parameters"]["properties"], "tool-schema ok")
check(all(x["enrolled"] for x in res), "enrolled_only defaults to true")
check(all(x["fit_now"] is not None and "hour_fit" in x for x in res), "fit_now / hour_fit present")

LUNCH = "2026-11-30T13:00:00+05:30"  # Monday lunch rush at the paid restaurant
chips = c.get("/categories/next", params={"merchant_id": PAID, "at": LUNCH}).json()
check(1 <= len(chips["options"]) <= 3 and chips["options"][0]["category"] == "dessert",
      f"/categories/next -> {[o['category'] for o in chips['options']]}")
d = c.post("/search", json={"paid_merchant_id": PAID, "at": LUNCH, "category": "dessert", "top_k": 3}).json()["results"]
check(d and all(x["category"] == "dessert" for x in d), f"category chip filter -> {[x['name'] for x in d]}")
fb = c.post("/search", json={"paid_merchant_id": PAID, "at": LUNCH, "category": "dessert", "top_k": 3,
                             "exclude_merchant_ids": [d[0]["merchant_id"]]}).json()["results"]
check(all(x["merchant_id"] != d[0]["merchant_id"] for x in fb), "exclude_merchant_ids fallback")
blk = c.post("/search", json={"paid_merchant_id": "M00748", "at": LUNCH, "category": "restaurant"}).json()
check(blk["results"] == [] and any("R0020" in x for x in blk["rules_applied"]), "block_categories rule beats chip")
paused = c.post("/search", json={"paid_merchant_id": "M00417", "at": "2026-11-30T22:30:00+05:30"}).json()
check(paused["referrals_paused"] and paused["results"] == [], "active_hours rule pauses referrals")

cas = c.post("/search", json={"paid_merchant_id": "M90001", "at": "2026-11-30T21:00:00+05:30"}).json()
check(cas["results"] and all(x["category"] != "dessert" for x in cas["results"])
      and any("R9001" in x for x in cas["rules_applied"]),
      f"Mulund demo: Casserts M90001 -> {[x['name'] for x in cas['results'][:3]]}")

bkc = c.get("/categories/next", params={"merchant_id": "M00000", "at": LUNCH}).json()["options"]
check(bkc and all(o["radius_m"] == 1000 and o["category"] != "restaurant" for o in bkc),
      f"sparse area (BKC M00000) chips widen to 1 km -> {[(o['category'], o['top_pick']['name']) for o in bkc]}")

print("\nsample /search response:\n" + json.dumps({**r, "results": res[:2]}, indent=2, ensure_ascii=False))

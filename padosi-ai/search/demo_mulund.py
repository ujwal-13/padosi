"""Mulund demo merchants (Casserts M90001 + 6 neighbours), mirrored from padosi-ai/backend/src/demoSeed.ts.

The backend invents these for the merchant demo; they are not in the seed CSVs. We derive the same rows the
backend writes (coordinates, hours, busyness, perks, rules, partner pairs) so search and backend agree.
Keep in sync with demoSeed.ts if it changes. Disable with PADOSI_DEMO_MULUND=0.
"""
from __future__ import annotations

import math
import os

CX, CY = 19.1722, 72.9548  # Casserts, Mulund West
# id, name, establishment, cuisines, category, dn (m north), de (m east), ticket, hours, perk, perk_cost, rating
MERCHANTS = [
    ("M90001", "Casserts", "Dessert Parlor", "Desserts, Waffles, Ice Cream, Cakes", "dessert", 0, 0, 320, [(660, 1410)], "Free topping on any sundae", 15, 4.4),
    ("M90002", "Mulund Chai Junction", "Beverage Shop", "Tea, Snacks", "chai", 110, 45, 60, [(420, 1350)], "Free bun maska with 2 chais", 10, 4.1),
    ("M90003", "Vada Pav Corner", "Quick Bites", "Street Food, Fast Food", "quick_bites", -150, 140, 90, [(540, 1320)], "Extra chutney and fried chilli", 5, 4.0),
    ("M90004", "Spice Route Kitchen", "Casual Dining", "North Indian, Chinese", "restaurant", 60, -170, 650, [(720, 930), (1140, 1439)], "Free masala papad", 20, 4.2),
    ("M90005", "Daily Grind Coffee", "Café", "Cafe, Coffee, Sandwich", "cafe", -230, -120, 280, [(480, 1320)], "Free size upgrade", 20, 4.3),
    ("M90006", "Baker's Basket", "Bakery", "Bakery, Cakes", "bakery", 300, 150, 220, [(480, 1290)], "Priority pickup", 0, 4.2),
    ("M90007", "Fresh Squeeze Juice Bar", "Beverage Shop", "Juices, Shakes", "beverages", -320, 260, 150, [(600, 1380)], "Free mint add-on", 5, 4.0),
]
RULES = [
    ("R9001", "M90001", "Don't send my customers to other dessert shops", {"block_categories": ["dessert"]}),
    ("R9002", "M90004", "Only send customers to places within 300 metres", {"max_distance_m": 300}),
]
PEAK = {"dessert": 16, "chai": 17, "quick_bites": 18, "restaurant": 21, "cafe": 11, "bakery": 18, "beverages": 16}
AFFINITY = {"dessert": 0.9, "chai": 0.7, "cafe": 0.7, "bakery": 0.5, "beverages": 0.6, "quick_bites": 0.5, "restaurant": 0.4}

IDS = {m[0] for m in MERCHANTS}


def enabled() -> bool:
    return os.getenv("PADOSI_DEMO_MULUND", "1") not in ("0", "false", "no")


def _hm(v: int) -> str:
    return f"{v // 60}:{v % 60:02d}"


def merge(seed) -> None:
    """Add the demo rows into a data.Seed instance (same shapes as the CSV loaders)."""
    for mid, name, est, cuis, cat, dn, de, ticket, hours, perk, cost, rating in MERCHANTS:
        lat = round(CX + dn / 111320, 7)
        lon = round(CY + de / (111320 * math.cos(math.radians(CX))), 7)
        seed.merchants[mid] = {
            "merchant_id": mid, "name": name, "establishment": est, "cuisines": cuis, "lat": lat, "lon": lon,
            "locality": "Mulund West", "address": f"{name}, Mulund West, Mumbai", "avg_cost_for_two": float(ticket * 2),
            "price_range": 3 if ticket > 500 else 2 if ticket > 200 else 1, "rating": rating, "votes": None,
            "source": "demo", "zomato_res_id": None, "osm_id": None, "category": cat, "hours_source": "parsed",
            "avg_ticket_inr": ticket, "lane_id": "mulund", "enrolled": True,
            "hours_text": ", ".join(f"{_hm(o)}-{_hm(c)}" for o, c in hours) + " (Mon-Sun)",
        }
        for dow in range(7):
            seed.hours[mid][dow].extend(hours)
        for wt in ("weekday", "weekend"):
            curve = seed.busy[(mid, wt)]
            for h in range(24):
                is_open = any(o <= h * 60 < c for o, c in hours)
                curve[h] = round(math.exp(-((h - PEAK[cat]) ** 2) / 8), 4) if is_open else 0.0
        i = int(mid[-2:])
        seed.perks[mid].append({"perk_id": f"P90{i:02d}", "perk_text": perk, "est_cost_inr": cost,
                                "cost_share_of_ticket": round(cost / ticket, 3)})
    for rid, mid, text, rj in RULES:
        seed.rules[mid].append({"rule_id": rid, "rule_text": text, "rule_json": rj})
    for a in MERCHANTS:
        for b in MERCHANTS:
            if a[0] == b[0]:
                continue
            d = round(math.hypot(a[5] - b[5], a[6] - b[6]), 1)
            if d > 500:
                continue
            aff = 0.1 if a[4] == b[4] else AFFINITY[b[4]]
            seed.pairs[(a[0], b[0])] = {"distance_m": d, "walk_min": round(d / 76, 1), "category_affinity": aff,
                                        "hour_fit": 0.5, "match_score": round(0.5 * aff + 0.3 * (1 - d / 500) + 0.1, 4)}

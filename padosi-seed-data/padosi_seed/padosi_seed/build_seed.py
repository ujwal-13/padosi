"""
Padosi seed-data builder.

Real Mumbai merchants (Zomato India 2019 + OpenStreetMap) -> merchants, hours, busyness,
partner pairs, then a simulated Paytm ledger with the Padosi "next stop" flow on top.

Usage:
  python -I build_seed.py --zomato <zomato_restaurants_in_India.csv> --upi <upi_transactions_2024.csv>
                          [--osm <mumbai_food.json>] [--profiles <hourly_profiles_external.csv>]
                          [--out seed] [--seed 42]

Timeline (Asia/Kolkata): 4 weeks, 2026-10-26 .. 2026-11-22.
  Weeks 1-2 = baseline (no Padosi). Weeks 3-4 = Padosi live (launch 2026-11-09), so the demo can
  show before/after paid visits per merchant.
"""
import argparse, json, math, os, re, sys
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------- config
START = datetime(2026, 10, 26)          # Monday
DAYS = 28
LAUNCH = datetime(2026, 11, 9)          # Padosi goes live (start of week 3)
FEE_PER_PAID_VISIT_INR = 5              # placeholder for the deck's [₹__] per paid visit
MAX_WALK_M = 500
LANES = {   # demo lanes: centre is computed from Zomato rows whose locality matches
    "bandra_west": ["Bandra West", "Pali Hill", "Hill Road"],
    "lower_parel": ["Lower Parel", "Kamala Mills", "Senapati Bapat Marg"],
    "andheri_lokhandwala": ["Lokhandwala"],
}
LANE_RADIUS_M = 600
LANE_CAP = 70

CATEGORIES = ["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]

# default hour-of-day busyness shapes: list of (peak_hour, width, height) + floor
SHAPES = {
    "restaurant":  [(13.5, 1.3, 1.0), (21.0, 1.6, 0.9)],
    "quick_bites": [(9.0, 1.2, 0.4), (13.5, 1.4, 1.0), (19.5, 1.8, 0.8)],
    "cafe":        [(10.5, 1.5, 0.8), (17.5, 1.8, 1.0)],
    "chai":        [(8.5, 1.3, 0.9), (11.5, 1.0, 0.5), (17.0, 1.5, 1.0)],
    "dessert":     [(15.0, 1.5, 0.5), (21.5, 1.6, 1.0)],
    "bakery":      [(8.5, 1.4, 0.9), (18.0, 1.6, 1.0)],
    "bar":         [(22.0, 1.8, 1.0)],
    "beverages":   [(12.0, 2.0, 0.8), (17.5, 2.0, 1.0)],
}
DEFAULT_HOURS = {  # (open, close) minutes from midnight when nothing parseable
    "restaurant": (11*60+30, 23*60+30), "quick_bites": (8*60, 23*60), "cafe": (8*60, 23*60),
    "chai": (6*60+30, 22*60), "dessert": (11*60, 24*60), "bakery": (7*60, 22*60),
    "bar": (18*60, 25*60+30), "beverages": (9*60, 23*60),
}
BASE_DAILY_TXN = {"restaurant": 90, "quick_bites": 130, "cafe": 80, "chai": 180,
                  "dessert": 70, "bakery": 95, "bar": 55, "beverages": 90}
WEEKEND_MULT = {"restaurant": 1.3, "quick_bites": 1.1, "cafe": 1.25, "chai": 0.85,
                "dessert": 1.4, "bakery": 1.1, "bar": 1.5, "beverages": 1.2}
DEFAULT_TICKET = {"restaurant": 420, "quick_bites": 180, "cafe": 260, "chai": 30,
                  "dessert": 160, "bakery": 140, "bar": 950, "beverages": 110}
# P(next category | source category) when the customer does not skip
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
SKIP_P = 0.84
PAYTM_APP_SHARE = 0.4   # share of payments made in the Paytm app (others: Soundbox/QR via other UPI apps)
PERKS = {
    "dessert": [("Free extra topping", 12), ("Free waffle cone upgrade", 15)],
    "chai": [("Free bun maska with 2 chais", 10), ("Free elaichi upgrade", 4)],
    "cafe": [("Free size upgrade", 20), ("Priority pickup", 0)],
    "bakery": [("Free cookie on bills over ₹200", 15), ("Fresh-batch priority", 0)],
    "restaurant": [("Free masala papad", 20), ("Priority table", 0)],
    "quick_bites": [("Free extra dip", 8), ("Priority pickup", 0)],
    "bar": [("Priority seating", 0), ("Free mocktail upgrade", 40)],
    "beverages": [("Free size upgrade", 15), ("Free extra shot", 10)],
}
RULE_TEMPLATES = [
    ("restaurant", "Don't send people to other restaurants", {"block_categories": ["restaurant"]}),
    ("restaurant", "Dusre restaurant ko customer mat bhejo, sirf dessert aur chai", {"allow_categories": ["dessert", "chai"]}),
    ("quick_bites", "Only send customers to places within 300 metres", {"max_distance_m": 300}),
    ("cafe", "No referrals after 9 PM", {"active_hours": [0, 21]}),
    ("cafe", "Don't send anyone to bars", {"block_categories": ["bar"]}),
    ("dessert", "Don't send to other dessert shops or bakeries", {"block_categories": ["dessert", "bakery"]}),
    ("chai", "Lunch time pe referral mat dikhao", {"blocked_hours": [12, 15]}),
    ("bakery", "Accept visitors only before 8 PM", {"accept_hours": [0, 20]}),
    ("bar", "Only refer to places open after 11 PM", {"partner_open_after": 23}),
]

# ----------------------------------------------------------------------------- helpers
def haversine(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2) - np.radians(lon1)
    a = np.sin(dp/2)**2 + np.cos(p1)*np.cos(p2)*np.sin(dl/2)**2
    return 2*r*np.arcsin(np.sqrt(a))

def shape_curve(cat):
    h = np.arange(24) + 0.5
    y = np.full(24, 0.03)
    for c, w, a in SHAPES[cat]:
        d = np.minimum(abs(h - c), 24 - abs(h - c))
        y += a * np.exp(-0.5 * (d / w) ** 2)
    return y / y.sum()

DAY_IDX = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
           "mo": 0, "tu": 1, "we": 2, "th": 3, "fr": 4, "sa": 5, "su": 6}

def parse_days(spec):
    """'Mon-Sat', 'Mon, Tue, Fri', 'Mo-Fr,Su' -> set of 0..6"""
    out = set()
    for part in re.split(r"[,&]", spec):
        part = part.strip().lower()
        m = re.match(r"([a-z]{2,3})[a-z]*\s*[-–�]\s*([a-z]{2,3})", part)
        if m and m.group(1)[:3] in DAY_IDX or (m and m.group(1)[:2] in DAY_IDX):
            a = DAY_IDX.get(m.group(1)[:3], DAY_IDX.get(m.group(1)[:2]))
            b = DAY_IDX.get(m.group(2)[:3], DAY_IDX.get(m.group(2)[:2]))
            if a is None or b is None:
                continue
            i = a
            while True:
                out.add(i)
                if i == b: break
                i = (i + 1) % 7
        else:
            k = part[:3] if part[:3] in DAY_IDX else part[:2]
            if k in DAY_IDX:
                out.add(DAY_IDX[k])
    return out

TIME_RE = r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)|12\s*noon|12\s*midnight|noon|midnight)"

def to_min(t):
    t = t.strip().lower().replace(" ", "")
    if "noon" in t: return 12*60
    if "midnight" in t: return 24*60
    m = re.match(r"(\d{1,2})(?::(\d{2}))?(am|pm)", t)
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if h == 12: h = 0
    if ap == "pm": h += 12
    return h*60 + mi

def parse_zomato_timings(s):
    """-> list of (dow, open_min, close_min) or None. close may exceed 1440 (past midnight)."""
    if not isinstance(s, str) or not s.strip():
        return None
    txt = s.replace("�", "-").replace("–", "-")
    if re.search(r"24\s*hours", txt, re.I):
        return [(d, 0, 1440) for d in range(7)]
    rows = []
    # split on '),' boundaries so day lists in parentheses stay intact
    for seg in re.split(r"(?<=\))\s*,\s*", txt):
        days_m = re.search(r"\(([^)]*)\)", seg) or re.match(r"\s*([A-Za-z]{3}[^0-9(]*?)\s*\(?\s*\d", seg)
        days = parse_days(days_m.group(1)) if days_m else set(range(7))
        if not days:
            days = set(range(7))
        for a, b in re.findall(TIME_RE + r"\s*(?:to|-)\s*" + TIME_RE, seg, re.I):
            o, c = to_min(a), to_min(b)
            if c <= o: c += 1440
            for d in days:
                rows.append((d, o, c))
    return rows or None

def parse_osm_hours(s):
    if not isinstance(s, str) or not s.strip():
        return None
    s = s.strip()
    if s == "24/7":
        return [(d, 0, 1440) for d in range(7)]
    rows = []
    for rule in s.split(";"):
        rule = rule.strip()
        m = re.match(r"^([A-Za-z,\- ]+?)?\s*((?:\d{1,2}:\d{2}-\d{1,2}:\d{2},?\s*)+|off|closed)$", rule)
        if not m:
            continue
        days = parse_days(m.group(1)) if m.group(1) else set(range(7))
        if m.group(2) in ("off", "closed"):
            rows = [r for r in rows if r[0] not in days]
            continue
        for ah, am_, bh, bm in re.findall(r"(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})", m.group(2)):
            o, c = int(ah)*60+int(am_), int(bh)*60+int(bm)
            if c <= o: c += 1440
            for d in days:
                rows.append((d, o, c))
    return rows or None

def zomato_category(est, cuisines, name):
    est = (est or "").lower(); cz = (cuisines or "").lower(); nm = (name or "").lower()
    if re.search(r"\b(chai|tea|chaayos|chai point)\b", nm) or (("tea" in cz) and "coffee" not in cz and "caf" in est):
        return "chai"
    if any(k in est for k in ["dessert", "sweet", "ice cream"]): return "dessert"
    if "bakery" in est: return "dessert" if "dessert" in cz and "bakery" not in cz else "bakery"
    if "caf" in est: return "cafe"
    if any(k in est for k in ["bar", "pub", "lounge", "microbrewery", "club"]): return "bar"
    if "beverage" in est: return "chai" if "tea" in cz else "beverages"
    if any(k in est for k in ["quick", "kiosk", "food truck", "paan"]): return "quick_bites"
    return "restaurant"

def osm_category(tags):
    a, sh = tags.get("amenity", ""), tags.get("shop", "")
    cz = (tags.get("cuisine", "") + " " + tags.get("name", "")).lower()
    if re.search(r"\b(chai|tea)\b", cz) or sh == "tea": return "chai"
    if a == "ice_cream" or sh in ("confectionery", "pastry", "sweets") or "dessert" in cz or "ice_cream" in cz:
        return "dessert"
    if sh == "bakery": return "bakery"
    if a == "cafe" or sh == "coffee": return "cafe"
    if a in ("bar", "pub"): return "bar"
    if a == "fast_food": return "quick_bites"
    if "juice" in cz: return "beverages"
    return "restaurant"

def norm_name(s):
    return re.sub(r"[^a-z0-9 ]", "", str(s).lower()).strip()

# ----------------------------------------------------------------------------- merchants
def load_zomato(path):
    z = pd.read_csv(path, low_memory=False, encoding="utf-8", encoding_errors="replace")
    z = z[z.city.astype(str).str.contains("Mumbai", case=False)].drop_duplicates("res_id")
    z = z[z.latitude.between(18.85, 19.35) & z.longitude.between(72.7, 73.1)]
    est = z.establishment.astype(str).str.strip("[]'\" ")
    out = pd.DataFrame({
        "name": z.name.values, "establishment": est.values, "cuisines": z.cuisines.values,
        "lat": z.latitude.values, "lon": z.longitude.values, "locality": z.locality.values,
        "address": z.address.values, "avg_cost_for_two": z.average_cost_for_two.values,
        "price_range": z.price_range.values, "rating": z.aggregate_rating.values, "votes": z.votes.values,
        "hours_text": z.timings.values, "source": "zomato_2019", "zomato_res_id": z.res_id.values,
        "osm_id": None,
    })
    out["category"] = [zomato_category(e, c, n) for e, c, n in zip(out.establishment, out.cuisines.astype(str), out.name)]
    return out

def load_osm(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    rows = []
    for el in data.get("elements", []):
        t = el.get("tags", {})
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is None or not t.get("name"):
            continue
        rows.append({"name": t["name"], "establishment": t.get("amenity") or t.get("shop"),
                     "cuisines": t.get("cuisine"), "lat": lat, "lon": lon,
                     "locality": t.get("addr:suburb") or t.get("addr:city"), "address": t.get("addr:street"),
                     "avg_cost_for_two": None, "price_range": None, "rating": None, "votes": None,
                     "hours_text": t.get("opening_hours"), "source": "osm",
                     "zomato_res_id": None, "osm_id": f"{el['type']}/{el['id']}", "category": osm_category(t)})
    return pd.DataFrame(rows)

def merge_sources(z, o):
    if o is None or o.empty:
        return z
    # OSM rows within 75 m of a Zomato row with an overlapping name are duplicates -> enrich Zomato
    keep = []
    zl, zo, zn = z.lat.values, z.lon.values, [set(norm_name(n).split()) for n in z.name]
    for i, r in o.iterrows():
        d = haversine(r.lat, r.lon, zl, zo)
        near = np.where(d < 75)[0]
        tok = set(norm_name(r["name"]).split())
        dup = [j for j in near if tok & zn[j]]
        if dup:
            j = dup[0]
            z.iat[j, z.columns.get_loc("osm_id")] = r.osm_id
            if isinstance(r.hours_text, str):
                z.iat[j, z.columns.get_loc("source")] = "zomato_2019+osm"
        else:
            keep.append(i)
    return pd.concat([z, o.loc[keep]], ignore_index=True)

# ----------------------------------------------------------------------------- busyness
def build_category_curves(upi_path, profiles_path):
    curves = {c: {"weekday": shape_curve(c), "weekend": shape_curve(c)} for c in CATEGORIES}
    notes = []
    if upi_path and os.path.exists(upi_path):
        u = pd.read_csv(upi_path)
        f = u[(u["merchant_category"] == "Food") & (u["transaction type"] == "P2M")]
        if len(f) > 1000:
            for wt, flag in (("weekday", 0), ("weekend", 1)):
                h = f[f.is_weekend == flag].hour_of_day.value_counts().reindex(range(24), fill_value=0).values.astype(float)
                h = h / h.sum()
                for c in ("restaurant", "quick_bites"):   # blend 30% Indian UPI food-payment shape
                    curves[c][wt] = 0.7*curves[c][wt] + 0.3*h
            notes.append(f"blended UPI 2024 Food P2M hour shape ({len(f)} txns) into restaurant/quick_bites")
    if profiles_path and os.path.exists(profiles_path):
        p = pd.read_csv(profiles_path)
        mapping = {"cafe": "cafe", "bakery": "bakery"}
        for seg, cat in mapping.items():
            for wt in ("weekday", "weekend"):
                s = p[(p.segment.astype(str).str.lower().str.contains(seg)) & (p.weekday_type == wt)]
                if len(s) >= 12:
                    h = s.groupby("hour").share.mean().reindex(range(24), fill_value=0).values
                    if h.sum() > 0:
                        curves[cat][wt] = 0.6*curves[cat][wt] + 0.4*(h/h.sum())
                        notes.append(f"blended external {seg} profile into {cat}/{wt}")
    for c in curves:
        for wt in curves[c]:
            curves[c][wt] = curves[c][wt] / curves[c][wt].sum()
    return curves, notes

# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zomato", required=True)
    ap.add_argument("--upi")
    ap.add_argument("--osm")
    ap.add_argument("--profiles")
    ap.add_argument("--out", default="seed")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    os.makedirs(a.out, exist_ok=True)
    log = []

    z = load_zomato(a.zomato); log.append(f"zomato mumbai merchants: {len(z)}")
    o = load_osm(a.osm) if a.osm and os.path.exists(a.osm) else None
    if o is not None: log.append(f"osm food POIs: {len(o)}")
    m = merge_sources(z, o).reset_index(drop=True)
    m.insert(0, "merchant_id", [f"M{i:05d}" for i in range(len(m))])
    log.append(f"merged merchants: {len(m)}")

    # hours
    hrows, hsrc = [], []
    for r in m.itertuples():
        parsed = parse_zomato_timings(r.hours_text) if str(r.source).startswith("zomato") else parse_osm_hours(r.hours_text)
        if not parsed and isinstance(r.hours_text, str):
            parsed = parse_osm_hours(r.hours_text) or parse_zomato_timings(r.hours_text)
        if parsed:
            hsrc.append("parsed")
        else:
            o_, c_ = DEFAULT_HOURS[r.category]
            parsed = [(d, o_, c_) for d in range(7)]
            hsrc.append("category_default")
        for d, op, cl in parsed:
            hrows.append((r.merchant_id, d, op, min(cl, 1440 + 6*60)))
    m["hours_source"] = hsrc
    hours = pd.DataFrame(hrows, columns=["merchant_id", "dow", "open_min", "close_min"]).drop_duplicates()
    log.append(f"hours parsed for {sum(s=='parsed' for s in hsrc)}/{len(m)} merchants")

    # ticket size
    afc = pd.to_numeric(m.avg_cost_for_two, errors="coerce")
    m["avg_ticket_inr"] = np.where(afc > 0, (afc / 2).round(), m.category.map(DEFAULT_TICKET)).astype(int)
    m.loc[m.category == "chai", "avg_ticket_inr"] = m.loc[m.category == "chai", "avg_ticket_inr"].clip(upper=120)

    # lanes
    m["lane_id"] = None
    loc = m.locality.astype(str)
    for lane, keys in LANES.items():
        sel = loc.str.contains("|".join(keys), case=False)
        if sel.sum() < 5:
            log.append(f"lane {lane}: too few rows, skipped"); continue
        clat, clon = m.loc[sel, "lat"].median(), m.loc[sel, "lon"].median()
        d = haversine(clat, clon, m.lat.values, m.lon.values)
        idx = np.where((d <= LANE_RADIUS_M) & m.lane_id.isna().values)[0]
        idx = idx[np.argsort(d[idx])][:LANE_CAP]
        m.loc[idx, "lane_id"] = lane
        log.append(f"lane {lane}: centre ({clat:.5f},{clon:.5f}), {len(idx)} merchants, "
                   + ", ".join(f"{k}={v}" for k, v in m.loc[idx, 'category'].value_counts().items()))
    lane_m = m[m.lane_id.notna()].copy()
    m["enrolled"] = False
    m.loc[lane_m.index, "enrolled"] = rng.random(len(lane_m)) < 0.8
    lane_m = m[m.lane_id.notna()].copy()

    # busyness per merchant (category curve x small per-merchant jitter, shifted ±1h)
    curves, cnotes = build_category_curves(a.upi, a.profiles); log += cnotes
    open_mask = {}  # (merchant_id, dow) -> bool[24]
    for r in hours.itertuples():
        k = (r.merchant_id, r.dow)
        arr = open_mask.setdefault(k, np.zeros(24, bool))
        for t in range(r.open_min, r.close_min, 60):
            arr[(t // 60) % 24] = True
    busy_rows, mcurve = [], {}
    for r in lane_m.itertuples():
        shift = rng.integers(-1, 2)
        for wt in ("weekday", "weekend"):
            c = np.roll(curves[r.category][wt], shift) * rng.uniform(0.85, 1.15, 24)
            c = c / c.sum()
            mcurve[(r.merchant_id, wt)] = c
            peak = c.max()
            for h in range(24):
                busy_rows.append((r.merchant_id, wt, h, round(float(c[h] / peak), 4)))
    busyness = pd.DataFrame(busy_rows, columns=["merchant_id", "weekday_type", "hour", "busyness"])

    # partner pairs inside each lane
    pair_rows = []
    for lane, g in lane_m.groupby("lane_id"):
        ids, la, lo, cats = g.merchant_id.values, g.lat.values, g.lon.values, g.category.values
        for i in range(len(g)):
            d = haversine(la[i], lo[i], la, lo)
            for j in np.where((d > 0) & (d <= MAX_WALK_M))[0]:
                aff = NEXT_PRIOR.get(cats[i], {}).get(cats[j], 0.0)
                ca, cb = mcurve[(ids[i], "weekday")], mcurve[(ids[j], "weekday")]
                ba, bb = ca / ca.max(), cb / cb.max()
                fit = float(np.mean(ba * (1 - np.roll(bb, -1))))   # A busy at h, B quiet at h+1
                dscore = math.exp(-d[j] / 300)
                score = 0.35*aff/0.5 + 0.35*fit/0.5 + 0.30*dscore
                pair_rows.append((ids[i], ids[j], lane, round(float(d[j]), 1), round(d[j] / 75, 1),
                                  round(aff, 3), round(fit, 4), round(min(score, 1.5), 4)))
    pairs = pd.DataFrame(pair_rows, columns=["merchant_a", "merchant_b", "lane_id", "distance_m",
                                             "walk_min", "category_affinity", "hour_fit", "match_score"])
    log.append(f"partner pairs within {MAX_WALK_M} m: {len(pairs)}")

    # perks and rules
    perk_rows, rule_rows = [], []
    enrolled = lane_m[m.loc[lane_m.index, "enrolled"]]
    perk_of = {}
    for r in enrolled.itertuples():
        txt, cost = PERKS[r.category][rng.integers(0, 2)]
        pid = f"P{len(perk_rows):04d}"
        perk_rows.append((pid, r.merchant_id, txt, cost, round(cost / max(r.avg_ticket_inr, 1), 3)))
        perk_of[r.merchant_id] = pid
        if rng.random() < 0.45:
            opts = [t for t in RULE_TEMPLATES if t[0] == r.category] or RULE_TEMPLATES
            cat, text, rj = opts[rng.integers(0, len(opts))]
            rule_rows.append((f"R{len(rule_rows):04d}", r.merchant_id, text, json.dumps(rj)))
    perks = pd.DataFrame(perk_rows, columns=["perk_id", "merchant_id", "perk_text", "est_cost_inr", "cost_share_of_ticket"])
    rules = pd.DataFrame(rule_rows, columns=["rule_id", "merchant_id", "rule_text", "rule_json"])
    rule_of = {r.merchant_id: json.loads(r.rule_json) for r in rules.itertuples()}

    # customers
    n_cust = 2500 * max(1, lane_m.lane_id.nunique())
    lanes_list = sorted(lane_m.lane_id.unique())
    customers = pd.DataFrame({
        "customer_id": [f"C{i:06d}" for i in range(n_cust)],
        "home_lane": rng.choice(lanes_list, n_cust),
        "age_group": rng.choice(["18-25", "26-35", "36-45", "46-60", "60+"], n_cust, p=[.3, .35, .18, .12, .05]),
        "padosi_affinity": rng.beta(2, 5, n_cust).round(3),   # how likely to act on a next-stop prompt
    })
    cust_by_lane = {l: customers[customers.home_lane == l].index.values for l in lanes_list}

    # baseline ledger
    votes = pd.to_numeric(lane_m.votes, errors="coerce").fillna(50)
    pop = (0.6 + 0.8 * (np.log1p(votes) / np.log1p(votes).max())).values
    tx = []
    for k, r in enumerate(lane_m.itertuples()):
        for day in range(DAYS):
            dt = START + timedelta(days=day)
            dow = dt.weekday(); wt = "weekend" if dow >= 5 else "weekday"
            om = open_mask.get((r.merchant_id, dow))
            if om is None or not om.any():
                continue
            lam = BASE_DAILY_TXN[r.category] * pop[k] * (WEEKEND_MULT[r.category] if dow >= 5 else 1.0)
            c = mcurve[(r.merchant_id, wt)] * om
            if c.sum() == 0: continue
            n_h = rng.poisson(lam * c / c.sum() * c.sum() ** 0.25)
            for h in np.nonzero(n_h)[0]:
                for _ in range(n_h[h]):
                    tx.append((r.merchant_id, dt + timedelta(hours=int(h), seconds=int(rng.integers(0, 3600)))))
    txn = pd.DataFrame(tx, columns=["merchant_id", "ts"])
    txn = txn.merge(lane_m[["merchant_id", "lane_id", "category", "avg_ticket_inr"]], on="merchant_id")
    txn["amount_inr"] = np.maximum(10, (txn.avg_ticket_inr * rng.lognormal(0, 0.35, len(txn))).round()).astype(int)
    cid = np.empty(len(txn), dtype=object)
    for l, pool in cust_by_lane.items():
        sel = (txn.lane_id == l).values
        # 85% of payments come from lane regulars, 15% from customers of any lane (visitors)
        pick = np.where(rng.random(sel.sum()) < 0.85, rng.choice(pool, sel.sum()), rng.integers(0, n_cust, sel.sum()))
        cid[sel] = customers.customer_id.values[pick]
    txn["customer_id"] = cid
    txn["payment_method"] = rng.choice(["UPI", "Paytm Wallet", "Card", "Paytm Postpaid"], len(txn), p=[.78, .1, .08, .04])
    txn["status"] = np.where(rng.random(len(txn)) < 0.985, "SUCCESS", "FAILED")
    txn["source"] = "organic"
    txn["pass_id"] = None
    txn = txn.sort_values("ts").reset_index(drop=True)
    log.append(f"organic transactions: {len(txn)}")

    # Padosi flow on live weeks -------------------------------------------------------
    # Only customers who paid through the Paytm app see the success screen ("Next stop?").
    lane_info = lane_m.set_index("merchant_id")
    cat_of = lane_info.category.to_dict(); ticket_of = lane_info.avg_ticket_inr.to_dict()
    lane_of = lane_info.lane_id.to_dict()
    rating_of = pd.to_numeric(lane_info.rating, errors="coerce").fillna(3.5).to_dict()
    enrolled_set = set(enrolled.merchant_id)
    pe = pairs[pairs.merchant_b.isin(enrolled_set)]
    cand = {}
    for a_, g in pe.groupby("merchant_a"):
        cand[a_] = list(zip(g.merchant_b, [cat_of[b] for b in g.merchant_b], g.distance_m, g.walk_min, g.category_affinity))
    quiet_of = {k: 1 - v / v.max() for k, v in mcurve.items()}
    prompts, passes, new_tx = [], [], []
    txn["paid_via_paytm_app"] = rng.random(len(txn)) < PAYTM_APP_SHARE
    live = txn[(txn.ts >= LAUNCH) & (txn.status == "SUCCESS") & txn.paid_via_paytm_app & txn.merchant_id.isin(enrolled_set)]
    aff = customers.set_index("customer_id").padosi_affinity.to_dict()
    for idx, src, ts, cust, scat in zip(live.index, live.merchant_id, live.ts, live.customer_id, live.category):
        rule = rule_of.get(src, {})
        if "active_hours" in rule and not (rule["active_hours"][0] <= ts.hour < rule["active_hours"][1]): continue
        if "blocked_hours" in rule and rule["blocked_hours"][0] <= ts.hour < rule["blocked_hours"][1]: continue
        arrive = ts + timedelta(minutes=20); adow, ah = arrive.weekday(), arrive.hour
        g = []
        for b, bc, d, wm, af in cand.get(src, ()):
            if bc in rule.get("block_categories", ()): continue
            if "allow_categories" in rule and bc not in rule["allow_categories"]: continue
            if d > rule.get("max_distance_m", 1e9): continue
            om = open_mask.get((b, adow))
            if om is None or not om[ah]: continue
            pr = rule_of.get(b, {})
            if "accept_hours" in pr and not (pr["accept_hours"][0] <= ah < pr["accept_hours"][1]): continue
            g.append((b, bc, d, wm, af))
        if not g: continue
        cats = {x[1] for x in g}
        options = [c for c in NEXT_PRIOR.get(scat, {}) if c in cats][:2]
        if not options: continue
        pid_prompt = f"Q{len(prompts):07d}"
        a_c = aff[cust]
        if rng.random() < SKIP_P - 0.6 * (a_c - 0.28):
            prompts.append((pid_prompt, idx, src, cust, ts, "|".join(options), "skip", None, False, None)); continue
        w = np.array([NEXT_PRIOR[scat][c] for c in options]); choice = options[rng.choice(len(options), p=w / w.sum())]
        wt = "weekend" if adow >= 5 else "weekday"
        scored = sorted(((0.4*math.exp(-d/300) + 0.3*quiet_of[(b, wt)][ah] + 0.4*af + 0.1*rating_of[b]/5, b, d, wm)
                         for b, bc, d, wm, af in g if bc == choice), reverse=True)
        fallback = False
        if len(scored) > 1 and rng.random() < 0.06:   # partner sold out / just closed -> next eligible stop
            scored = scored[1:]; fallback = True
        _, b, d, wm = scored[0]
        pass_id = f"PS{len(passes):07d}"
        prompts.append((pid_prompt, idx, src, cust, ts, "|".join(options), choice, b, fallback, pass_id))
        p_redeem = 0.28 * math.exp(-d / 450) + 0.08 + 0.3 * a_c + 0.1 * quiet_of[(b, wt)][ah]
        exp = ts + timedelta(hours=3)
        if rng.random() < min(p_redeem, 0.85):
            gap = timedelta(minutes=float(wm + rng.lognormal(math.log(12), 0.6)))
            amt = int(max(10, ticket_of[b] * rng.lognormal(0, 0.3)))
            new_tx.append((b, ts + gap, lane_of[b], cat_of[b], ticket_of[b], amt, cust,
                           ["UPI", "Paytm Wallet"][int(rng.random() < .15)], "SUCCESS", "padosi_referral", pass_id, True))
            passes.append((pass_id, idx, src, b, cust, ts, exp, perk_of.get(b), "redeemed", ts + gap, amt, FEE_PER_PAID_VISIT_INR))
        else:
            passes.append((pass_id, idx, src, b, cust, ts, exp, perk_of.get(b), "expired", None, None, 0))

    nt = pd.DataFrame(new_tx, columns=["merchant_id", "ts", "lane_id", "category", "avg_ticket_inr", "amount_inr",
                                       "customer_id", "payment_method", "status", "source", "pass_id", "paid_via_paytm_app"])
    txn["src_index"] = txn.index
    txn = pd.concat([txn, nt], ignore_index=True).sort_values("ts").reset_index(drop=True)
    txn.insert(0, "txn_id", [f"T{i:08d}" for i in range(len(txn))])
    idx_to_txn = dict(zip(txn.src_index.dropna().astype(int), txn.txn_id[txn.src_index.notna()]))
    pass_redeem_txn = dict(zip(txn.pass_id.dropna(), txn.txn_id[txn.pass_id.notna()]))
    txn = txn.drop(columns=["src_index", "avg_ticket_inr", "category", "lane_id"])

    prompts = pd.DataFrame(prompts, columns=["prompt_id", "src_idx", "merchant_id", "customer_id", "shown_at",
                                             "options", "choice", "matched_merchant_id", "fallback_used", "pass_id"])
    prompts.insert(1, "txn_id", prompts.src_idx.map(idx_to_txn)); prompts = prompts.drop(columns="src_idx")
    passes = pd.DataFrame(passes, columns=["pass_id", "src_idx", "from_merchant_id", "to_merchant_id", "customer_id",
                                           "issued_at", "expires_at", "perk_id", "status", "redeemed_at",
                                           "redeemed_amount_inr", "fee_inr"])
    passes.insert(1, "source_txn_id", passes.src_idx.map(idx_to_txn)); passes = passes.drop(columns="src_idx")
    passes["redeemed_txn_id"] = passes.pass_id.map(pass_redeem_txn)
    passes["pass_code"] = [f"PDS-{x:06X}" for x in rng.integers(0, 16**6, len(passes))]

    # weekly partner report
    rp = passes[passes.status == "redeemed"].copy()
    rp["week_start"] = pd.to_datetime(rp.issued_at).dt.to_period("W-SUN").dt.start_time.dt.date
    weekly = rp.groupby(["week_start", "to_merchant_id", "from_merchant_id"]).agg(
        paid_visits=("pass_id", "count"), revenue_inr=("redeemed_amount_inr", "sum"), fees_inr=("fee_inr", "sum")).reset_index()
    weekly = weekly.rename(columns={"to_merchant_id": "receiving_merchant_id", "from_merchant_id": "sending_merchant_id"})

    # write
    m_out = m.drop(columns=["hours_text"]).assign(hours_text=m.hours_text)
    for c in ("zomato_res_id", "price_range", "votes"):
        m_out[c] = pd.to_numeric(m_out[c], errors="coerce").round().astype("Int64")
    passes["redeemed_amount_inr"] = passes.redeemed_amount_inr.astype("Int64")
    weekly[["revenue_inr", "fees_inr"]] = weekly[["revenue_inr", "fees_inr"]].round().astype("Int64")
    files = {"merchants": m_out, "merchant_hours": hours, "hourly_busyness": busyness, "partner_pairs": pairs,
             "perks": perks, "referral_rules": rules, "customers": customers, "transactions": txn,
             "next_stop_prompts": prompts, "passes": passes, "weekly_partner_report": weekly}
    for name, df in files.items():
        df.to_csv(os.path.join(a.out, f"{name}.csv"), index=False)
        log.append(f"wrote {name}.csv ({len(df)} rows)")
    # headline metrics
    n_p = len(prompts); n_acc = int((prompts.choice != "skip").sum()); n_red = int((passes.status == "redeemed").sum())
    log.append(f"PILOT METRICS weeks 3-4: prompts={n_p}, acceptance={n_acc/max(n_p,1):.1%}, "
               f"pass redemption={n_red/max(len(passes),1):.1%}, paid visits={n_red}, "
               f"paid visits/merchant/week={n_red/max(len(enrolled_set),1)/2:.1f}")
    with open(os.path.join(a.out, "build_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    print("\n".join(log))

if __name__ == "__main__":
    main()

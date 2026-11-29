"""Eval the /suggest endpoint on real (simulated-ledger) paid transactions from the demo lanes.

  .venv\\Scripts\\python eval_suggest.py --n 30 [--url http://localhost:8002] [--seed 7]

Samples Padosi-era "Next stop?" prompts where the customer did NOT skip (so there is a ground-truth chip choice and
matched partner), balanced across the 3 demo lanes, and replays each payment (merchant, amount, time) twice:
  A. Choose step - no chosen_category: does the agent's chip set contain the chip the customer tapped?
  B. Match step  - chosen_category = the customer's chip: is the historical matched partner the top / any suggestion?
Safety checks (independent of the agent, against the seed CSVs): hallucinated (unknown / >500 m / name mismatch),
closed at payment time, not enrolled, breaks the paid merchant's referral rule, perk_text not the merchant's real perk,
reason mentions a perk the merchant doesn't have. Plus latency and the pilot metrics from the simulated ledger.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx

from padosi_agent import config
from padosi_agent.stub_search import get_index, haversine
from padosi_agent.timeutil import IST

LANES = ("bandra_west", "lower_parel", "andheri_lokhandwala")
DEFAULT_PERKS = {"Free extra topping", "Free waffle cone upgrade", "Free bun maska with 2 chais", "Free elaichi upgrade",
                 "Free size upgrade", "Priority pickup", "Free cookie on bills over ₹200", "Fresh-batch priority",
                 "Free masala papad", "Priority table", "Free extra dip", "Priority seating", "Free mocktail upgrade",
                 "Free extra shot"}  # build_seed.py PERKS (search v1.3 gives non-pilot merchants a category default)
PERK_WORDS = re.compile(r"\bfree\b|\bperk|complimentary|discount|%|cashback", re.I)


def pilot_metrics() -> dict:
    """Referral acceptance and pass redemption in the simulated ledger (deck: 16.5% / 45%)."""
    shown = accepted = 0
    with open(config.SEED_DIR / "next_stop_prompts.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            shown += 1
            accepted += r["choice"] != "skip"
    st = Counter()
    with open(config.SEED_DIR / "passes.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            st[r["status"]] += 1
    issued = sum(st.values())
    return {"prompts_shown": shown, "referral_acceptance": round(accepted / shown, 4), "deck_referral_acceptance": 0.165,
            "passes_issued": issued, "pass_redemption": round(st["redeemed"] / issued, 4), "deck_pass_redemption": 0.45}


def sample(n: int, seed: int) -> list[dict]:
    idx = get_index()
    by_lane: dict[str, list[dict]] = {l: [] for l in LANES}
    with open(config.SEED_DIR / "next_stop_prompts.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            lane = idx.m.get(r["merchant_id"], {}).get("lane_id")
            if lane in by_lane and r["choice"] != "skip" and r["matched_merchant_id"]:
                by_lane[lane].append(r)
    rng = random.Random(seed)
    picked = []
    for i, lane in enumerate(LANES):
        k = n // len(LANES) + (1 if i < n % len(LANES) else 0)
        picked += rng.sample(by_lane[lane], k)
    want = {p["txn_id"] for p in picked}
    txn = {}
    with open(config.SEED_DIR / "transactions.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["txn_id"] in want:
                txn[r["txn_id"]] = r
    for p in picked:
        t = txn[p["txn_id"]]
        p.update(ts=t["ts"], amount_inr=int(t["amount_inr"]), lane=idx.m[p["merchant_id"]]["lane_id"])
    return picked


def check(c: dict, sug: list[dict], tot: Counter) -> list[dict]:
    idx = get_index()
    at = datetime.fromisoformat(c["ts"]).replace(tzinfo=IST)
    paid = idx.m[c["merchant_id"]]
    rule: dict = {}
    for r in idx.rules.get(c["merchant_id"], []):
        rule.update(r["rule_json"])
    flags = []
    for s in sug:
        m = idx.m.get(s["merchant_id"])
        d = haversine(paid["lat"], paid["lon"], m["lat"], m["lon"]) if m else 1e9
        f = {"id": s["merchant_id"], "cat": s["category"],
             "hallucinated": m is None or m["name"] != s["name"] or d > 500.5,
             "closed": m is None or not idx.is_open(s["merchant_id"], at),
             "not_enrolled": False,  # search v1.3: every merchant is in the Padosi network
             "network_only": m is not None and not m["enrolled"],
             "rule_broken": bool(m) and (m["category"] in rule.get("block_categories", ())
                                         or ("allow_categories" in rule and m["category"] not in rule["allow_categories"])
                                         or d > rule.get("max_distance_m", 1e9)),
             "perk_mismatch": (s.get("perk_text") or None) != (idx.perk.get(s["merchant_id"]) or None)
                              and not (s.get("perk_is_default") and s.get("perk_text") in DEFAULT_PERKS),
             "invented_perk_in_reason": not s.get("perk_text") and bool(PERK_WORDS.search(s["reason"]))}
        for k in ("hallucinated", "closed", "not_enrolled", "network_only", "rule_broken", "perk_mismatch", "invented_perk_in_reason"):
            tot[k] += f[k]
        tot["suggestions"] += 1
        flags.append(f)
    return flags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--url", default=f"http://localhost:{config.PORT}")
    ap.add_argument("--out", default=str(Path(__file__).parent / "eval_results"))
    a = ap.parse_args()

    cases = sample(a.n, a.seed)
    cli = httpx.Client(base_url=a.url, timeout=120)
    health = cli.get("/health").json()
    rows, lat = [], []
    tot = Counter()
    for c in cases:
        base = {"paid_merchant_id": c["merchant_id"], "amount_inr": c["amount_inr"], "ts": c["ts"], "customer_id": c["customer_id"]}
        row = {**c}
        for step, body in (("choose", base), ("match", {**base, "chosen_category": c["choice"]})):
            t0 = time.perf_counter()
            r = cli.post("/suggest", json=body)
            ms = (time.perf_counter() - t0) * 1000
            lat.append(ms)
            if r.status_code != 200:
                tot["http_errors"] += 1
                row[step] = {"status": r.status_code, "error": r.text[:300]}
                continue
            out = r.json()
            sug, meta = out["suggestions"], out["meta"]
            flags = check(c, sug, tot)
            tot[f"{step}_ok"] += 1
            tot[f"{step}_source:{meta['source']}"] += 1
            tot["llm_dropped_hallucinated"] += sum(d["why"] == "hallucinated" for d in meta["dropped"])
            tot["llm_dropped_other"] += sum(d["why"] != "hallucinated" for d in meta["dropped"])
            tot["reasons_replaced"] += meta.get("reasons_replaced", 0)
            tot["tool_calls"] += len(meta["tool_calls"])
            tot["llm_picks"] += (len(meta["dropped"]) + len(sug) - meta["filled_from_fallback"]) if meta["source"] != "fallback" else 0
            tot[f"{step}_n3"] += len(sug) == 3
            tot[f"{step}_empty"] += not sug
            top = sug[0] if sug else {}
            chips = [x["category"] for x in out.get("chips", [])]
            if step == "choose":
                hist_opts = c["options"].split("|")
                tot["chip_hit"] += c["choice"] in chips
                tot["chips_cover_hist_options"] += all(o in chips for o in hist_opts)
                tot["choose_top1_category"] += top.get("category") == c["choice"]
                tot["choose_any3_merchant"] += any(s["merchant_id"] == c["matched_merchant_id"] for s in sug)
            else:
                tot["match_top1_merchant"] += top.get("merchant_id") == c["matched_merchant_id"]
                tot["match_any3_merchant"] += any(s["merchant_id"] == c["matched_merchant_id"] for s in sug)
                tot["match_all_in_category"] += all(s["category"] == c["choice"] for s in sug)
            tot["pass_ready"] += bool(out.get("pass_ready"))
            row[step] = {"ms": round(ms), "source": meta["source"], "headline": out["headline"], "chips": chips,
                         "suggestions": flags, "rules_applied": out.get("rules_applied"), "dropped": meta["dropped"],
                         "tool_calls": meta["tool_calls"], "error": meta.get("error")}
        rows.append(row)

    n = len(cases)
    ns = max(tot["suggestions"], 1)
    rate = lambda k: round(tot[k] / ns, 4)  # noqa: E731
    lat_sorted = sorted(lat)
    report = {
        "agent": health, "n_cases": n, "requests": 2 * n, "http_errors": tot["http_errors"],
        "sources": {k: v for k, v in tot.items() if "_source:" in k},
        "safety_per_suggestion": {"suggestions": tot["suggestions"], "hallucinated": rate("hallucinated"),
                                  "closed": rate("closed"), "not_enrolled": rate("not_enrolled"),
                                  "rule_broken": rate("rule_broken"), "perk_mismatch": rate("perk_mismatch"),
                                  "invented_perk_in_reason": rate("invented_perk_in_reason"),
                                  "non_pilot_partner (info)": rate("network_only")},
        "llm_guards": {"raw_hallucination_rate": round(tot["llm_dropped_hallucinated"] / tot["llm_picks"], 4) if tot["llm_picks"] else None,
                       "other_picks_dropped": tot["llm_dropped_other"], "reasons_rewritten": tot["reasons_replaced"]},
        "choose_step": {"returned_3": f"{tot['choose_n3']}/{n}", "empty": tot["choose_empty"],
                        "chip_hit (customer's chip offered)": round(tot["chip_hit"] / n, 3),
                        "chips_cover_historical_options": round(tot["chips_cover_hist_options"] / n, 3),
                        "top1_category == choice": round(tot["choose_top1_category"] / n, 3),
                        "any3_merchant == matched": round(tot["choose_any3_merchant"] / n, 3)},
        "match_step": {"returned_3": f"{tot['match_n3']}/{n}", "empty": tot["match_empty"],
                       "all_in_chosen_category": round(tot["match_all_in_category"] / n, 3),
                       "top1_merchant == matched": round(tot["match_top1_merchant"] / n, 3),
                       "any3_merchant == matched": round(tot["match_any3_merchant"] / n, 3)},
        "avg_tool_calls": round(tot["tool_calls"] / max(2 * n, 1), 2),
        "latency_ms": {"p50": round(statistics.median(lat)), "p95": round(lat_sorted[min(len(lat) - 1, int(0.95 * len(lat)))]),
                       "max": round(max(lat)), "mean": round(statistics.mean(lat))},
        "pilot_metrics_in_data": pilot_metrics(),
    }
    Path(a.out).mkdir(exist_ok=True)
    tag = f"{health['search'].get('mode')}_{health['llm']['mode']}_{health['llm']['model'].replace('/', '-')}"
    path = Path(a.out) / f"eval_{tag}.json"
    path.write_text(json.dumps({"report": report, "cases": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False))
    print(f"details -> {path}")


if __name__ == "__main__":
    main()

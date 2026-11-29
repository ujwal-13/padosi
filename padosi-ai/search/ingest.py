"""Build the Qdrant collection: one point per merchant (vector = embedding of a descriptive text).

    python ingest.py            # (re)create collection and upsert all merchants
    python ingest.py --dry-run  # print a few embedding texts, no Qdrant/embedding calls
    python ingest.py --only demo           # upsert just the Mulund demo merchants (M90001-M90007)
"""
from __future__ import annotations

import argparse
import sys
import time

from qdrant_client import models

import config
import data
from embed import get_embedder
from qdrant_store import client, point_id

PRICE_WORDS = {1: "budget / cheap", 2: "affordable, mid-range", 3: "pricey", 4: "premium, expensive"}
CATEGORY_WORDS = {
    "restaurant": "restaurant, sit-down meal",
    "quick_bites": "quick bites, fast food, snacks",
    "cafe": "cafe, coffee, hangout",
    "chai": "chai, tea stall",
    "dessert": "desserts, sweets, ice cream",
    "bakery": "bakery, cakes, pastries, bread",
    "bar": "bar, pub, drinks, nightlife",
    "beverages": "beverages, juices, shakes",
}


def embed_text(m: dict, perk: str | None, reviews: list[str]) -> str:
    parts = [f"{m['name']}."]
    parts.append(f"Type: {CATEGORY_WORDS.get(m['category'], m['category'])}"
                 + (f" ({m['establishment']})." if m.get("establishment") else "."))
    if m.get("cuisines"):
        parts.append(f"Cuisines: {m['cuisines']}.")
    if m.get("locality"):
        parts.append(f"Located in {m['locality']}, Mumbai.")
    price = []
    if m.get("avg_ticket_inr"):
        price.append(f"about Rs {m['avg_ticket_inr']} per person")
    if m.get("price_range"):
        price.append(PRICE_WORDS.get(m["price_range"], ""))
    if price:
        parts.append("Price: " + ", ".join(p for p in price if p) + ".")
    if m.get("rating"):
        parts.append(f"Rated {m['rating']}/5.")
    if m.get("veg") is True:
        parts.append("Pure veg, vegetarian only.")
    if perk:
        parts.append(f"Padosi perk: {perk}.")
    if reviews:
        parts.append("Reviews: " + " | ".join(reviews))
    return " ".join(parts)


def payload(m: dict, perk: str | None, perks: list[dict], text: str) -> dict:
    p = dict(m)
    p["location"] = {"lat": m["lat"], "lon": m["lon"]}
    p["lane_id"] = m.get("lane_id") or "none"  # keyword index friendly
    p["perk_text"] = perk
    p["perks"] = perks
    p["embed_text"] = text
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--only", default="", help="comma-separated merchant ids, or 'demo'; upsert without recreating")
    args = ap.parse_args()

    s = data.seed()
    reviews = data.review_snippets(s.merchants)
    ids = sorted(s.merchants)
    if args.only:
        import demo_mulund
        want = demo_mulund.IDS if args.only == "demo" else {x.strip() for x in args.only.split(",") if x.strip()}
        missing = want - set(ids)
        if missing:
            sys.exit(f"unknown merchant ids: {sorted(missing)}")
        ids = sorted(want)
    texts = [embed_text(s.merchants[i], s.perk_text(i), reviews.get(i, [])) for i in ids]
    print(f"{len(ids)} merchants, {len(reviews)} with review snippets")
    if args.dry_run:
        for t in texts[:3] + [texts[ids.index(next(i for i in ids if i in reviews))]]:
            print("-", t.encode("ascii", "replace").decode())
        return

    emb = get_embedder()
    t0 = time.time()
    dim = len(emb.embed_docs([texts[0]])[0])
    print(f"embedder={emb.name} dim={dim}")

    qc = client()
    aliases = {a.alias_name: a.collection_name for a in qc.get_aliases().aliases}
    live = aliases.get(config.COLLECTION) or (config.COLLECTION if qc.collection_exists(config.COLLECTION) else None)
    if args.only:
        if not live:
            sys.exit("collection missing: run a full ingest first")
        built = config.HERE / ".embedder"
        if built.exists() and built.read_text().split()[0] != emb.name:
            sys.exit(f"collection was built with {built.read_text().split()[0]}, current embedder is {emb.name}")
        target = config.COLLECTION  # alias or real name both accept upserts
    else:
        # zero-downtime: build a fresh versioned collection, swap the alias only when it is complete
        target = f"{config.COLLECTION}__{time.strftime('%Y%m%d_%H%M%S')}"
        qc.create_collection(target, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE))
        qc.create_payload_index(target, "location", models.PayloadSchemaType.GEO)
        for f in ("category", "lane_id", "merchant_id"):
            qc.create_payload_index(target, f, models.PayloadSchemaType.KEYWORD)
        qc.create_payload_index(target, "enrolled", models.PayloadSchemaType.BOOL)
        print(f"building '{target}' (live '{config.COLLECTION}' keeps serving: {live})")

    for i in range(0, len(ids), args.batch):
        bid, btx = ids[i:i + args.batch], texts[i:i + args.batch]
        vecs = emb.embed_docs(btx)
        qc.upsert(target, points=[
            models.PointStruct(id=point_id(mid), vector=v,
                               payload=payload(s.merchants[mid], s.perk_text(mid), s.perks.get(mid, []), tx))
            for mid, v, tx in zip(bid, vecs, btx)
        ])
        print(f"  upserted {min(i + args.batch, len(ids))}/{len(ids)}", flush=True)

    n = qc.count(target, exact=True).count
    print(f"done: upserted {len(ids)}; '{target}' has {n} points ({time.time() - t0:.1f}s)")
    if args.only:
        return
    if n != len(ids):
        sys.exit(f"expected {len(ids)} points, got {n}; alias NOT switched, live collection untouched")
    ops = []
    if config.COLLECTION in aliases:
        ops.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=config.COLLECTION)))
    elif live:  # first migration: a real collection holds the name; drop it right before creating the alias
        qc.delete_collection(config.COLLECTION)
    ops.append(models.CreateAliasOperation(create_alias=models.CreateAlias(
        collection_name=target, alias_name=config.COLLECTION)))
    qc.update_collection_aliases(change_aliases_operations=ops)  # atomic swap
    print(f"alias '{config.COLLECTION}' -> '{target}'")
    if live and live != config.COLLECTION and live != target:
        qc.delete_collection(live)
        print(f"deleted old collection '{live}'")
    # remember which embedder built the collection so the API can warn on a mismatch
    (config.HERE / ".embedder").write_text(f"{emb.name}\n{dim}\n", encoding="utf-8")


if __name__ == "__main__":
    main()

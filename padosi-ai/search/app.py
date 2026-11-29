"""Padosi search service (FastAPI, port 8001). Contract: ../CONTRACT.md

    uvicorn app:app --port 8001
"""
from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

import config
import data
import engine

Category = Literal["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]

app = FastAPI(title="Padosi search", version="1.0")


class SearchRequest(BaseModel):
    lat: float | None = Field(None, description="Customer latitude. Optional if paid_merchant_id is given.")
    lon: float | None = Field(None, description="Customer longitude. Optional if paid_merchant_id is given.")
    paid_merchant_id: str | None = Field(None, description="Merchant the customer just paid at, e.g. 'M00096'.")
    query: str = Field("", description="Free-text intent, e.g. 'something sweet', 'quiet cafe'. Empty = context ranking.")
    radius_m: int = Field(500, ge=50, le=2000, description="Search radius in metres.")
    top_k: int = Field(10, ge=1, le=50, description="Max results.")
    at: str | None = Field(None, description="ISO8601 time (IST if naive). Default: now.")
    category: Category | list[Category] | None = Field(
        None, description="Category chip the customer picked, e.g. 'dessert' or ['dessert','chai'].")
    categories: list[Category] | None = Field(None, description="Deprecated alias of `category`.")
    enrolled_only: bool = Field(True, description="Only Padosi network (enrolled) merchants. Default true.")
    exclude_merchant_ids: list[str] = Field(
        default_factory=list, description="Merchants to leave out, e.g. a partner found closed/sold out (fallback).")
    open_only: bool = Field(True, description="Drop merchants closed at `at` (and on arrival if arrive_in_min > 0).")
    arrive_in_min: int = Field(0, ge=0, le=240, description="Minutes before the customer sets off; when > 0 results "
                               "are judged at arrival (at + walk + arrive_in_min): open_on_arrival, busyness_on_arrival, "
                               "closes_in_min.")

    @model_validator(mode="after")
    def _need_location(self):
        if (self.lat is None or self.lon is None) and not self.paid_merchant_id:
            raise ValueError("lat and lon are required unless paid_merchant_id is given")
        return self


@app.on_event("startup")
def _warm() -> None:
    """Load seed + embedder and touch Qdrant once, so the first real request is not a ~2.6 s cold start."""
    data.seed()
    try:
        from embed import get_embedder
        get_embedder().embed_query("warm up")
        engine.search_nearby(paid_merchant_id="M00096", top_k=1)
        engine.search_nearby(paid_merchant_id="M00096", query="dessert", top_k=1)
    except Exception as e:  # noqa: BLE001  (health will report the problem)
        print(f"warm-up skipped: {e}")


@app.get("/health")
def health() -> dict:
    from urllib.parse import urlparse
    host = urlparse(config.QDRANT_URL).hostname or "embedded"
    out = {"status": "ok", "qdrant": "ok", "qdrant_host": host, "collection": config.COLLECTION, "points": 0,
           "embedder": None}
    try:
        from embed import get_embedder
        out["embedder"] = get_embedder().name
        built = (config.HERE / ".embedder")
        if built.exists() and built.read_text().split()[0] != out["embedder"]:
            out["status"] = "degraded"
            out["warning"] = f"collection built with {built.read_text().split()[0]}; re-run ingest.py"
        out["points"] = engine.qc().count(config.COLLECTION, exact=True).count
        if out["points"] == 0:
            out["status"] = "degraded"
    except Exception as e:  # noqa: BLE001
        out.update(status="degraded", qdrant=f"error: {type(e).__name__}: {e}"[:300])
    return out


@app.post("/search")
def search(req: SearchRequest) -> dict:
    try:
        return engine.search_nearby(**req.model_dump())
    except engine.UnknownMerchant as e:
        raise HTTPException(404, f"unknown merchant {e.args[0]}")
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/merchant/{merchant_id}")
def merchant(merchant_id: str, at: str | None = None) -> dict:
    try:
        return engine.merchant_detail(merchant_id, at)
    except engine.UnknownMerchant:
        raise HTTPException(404, f"unknown merchant {merchant_id}")


@app.get("/categories/next")
def categories_next(merchant_id: str, at: str | None = None, lat: float | None = None, lon: float | None = None,
                    radius_m: int = 500, arrive_in_min: int = 0) -> dict:
    try:
        return engine.next_categories(merchant_id, at=at, lat=lat, lon=lon, radius_m=radius_m,
                                      arrive_in_min=arrive_in_min)
    except engine.UnknownMerchant:
        raise HTTPException(404, f"unknown merchant {merchant_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))


def tool_schema() -> dict:
    params = SearchRequest.model_json_schema()
    params.pop("title", None)
    for p in params.get("properties", {}).values():
        p.pop("title", None)
        # flatten Optional[...] anyOf into something every OpenAI-compatible server accepts
        if "anyOf" in p:
            non_null = [x for x in p.pop("anyOf") if x.get("type") != "null"]
            if len(non_null) == 1:
                p.update(non_null[0])
            elif non_null:
                p["anyOf"] = non_null
        if p.get("default", 0) is None:
            p.pop("default")
    defs = params.pop("$defs", {})

    def inline(node):  # resolve $ref (the Category enum) so the schema is self-contained
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(dict(defs[node["$ref"].split("/")[-1]]))
            return {k: inline(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [inline(x) for x in node]
        return node

    params = inline(params)
    params["additionalProperties"] = False
    return {
        "type": "function",
        "function": {
            "name": "search_nearby",
            "description": (
                "Find next-stop merchants within walking distance (default 500 m) of a Paytm customer who just paid "
                "at paid_merchant_id in Mumbai. Applies the paid merchant's referral rules, excludes it, and by "
                "default returns only places open now. Each result has distance_m, walk_min, open_now, busyness_now "
                "(0-1), fit_now (origin busy x partner quiet now), hour_fit, perk_text, match_score (partner fit), rating, "
                "avg_ticket_inr and score (higher = better). Only Padosi network merchants by default. Use `category` "
                "for the chip the customer picked, `query` for intent like 'something sweet' or 'quiet coffee', and "
                "`exclude_merchant_ids` to fall back when a suggested partner is closed or sold out."
            ),
            "parameters": params,
        },
    }


@app.get("/tool-schema")
def get_tool_schema() -> dict:
    return tool_schema()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=config.PORT)

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class SuggestRequest(BaseModel):
    lat: Optional[float] = None
    lon: Optional[float] = None
    paid_merchant_id: str
    amount_inr: Optional[float] = None
    ts: Optional[str] = Field(None, description="ISO8601 time of payment; naive = IST. Default now.")
    user_query: Optional[str] = None
    customer_id: Optional[str] = None
    chosen_category: Optional[Literal["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]] = Field(
        None, description="Chip the customer tapped. Set -> rank only within it. Absent -> agent proposes chips + suggestions.")
    exclude_merchant_ids: list[str] = Field(default_factory=list, description="Partners to skip (closed, sold out, already declined).")


class Chip(BaseModel):
    category: str
    label: str


class Suggestion(BaseModel):
    merchant_id: str
    name: str
    category: str
    walk_min: Optional[float] = None
    distance_m: Optional[float] = None
    perk_text: Optional[str] = None
    busyness_now: Optional[float] = None
    reason: str = Field(..., max_length=140)
    confidence: float = Field(..., ge=0, le=1)
    perk_is_default: bool = False  # generic category perk from search v1.3, not merchant-specific
    pass_ready: bool = True  # pilot partner (seed_enrolled) -> backend can issue the one-time pass


class SuggestResponse(BaseModel):
    suggestions: list[Suggestion]
    headline: str = Field(..., max_length=100)
    chips: list[Chip] = []
    rules_applied: list[str] = []
    pass_ready: bool = False
    partner_merchant_id: Optional[str] = None  # top suggestion; backend issues the pass for the one the customer picks


class SuggestMeta(BaseModel):
    """Debug info, returned under `meta` (the app can ignore it)."""
    source: str  # llm_tools | llm_json | fallback
    model: Optional[str] = None
    tool_calls: list[dict] = []
    candidates_seen: int = 0
    dropped: list[dict] = []  # LLM picks we rejected (hallucinated / closed / duplicate)
    filled_from_fallback: int = 0
    reasons_replaced: int = 0  # LLM reasons rewritten because they mentioned a perk the data doesn't have
    filtered: dict = {}  # search hits the agent removed before the LLM saw them, by reason
    referrals_paused: bool = False
    paid_merchant: Optional[dict] = None
    latency_ms: int = 0
    error: Optional[str] = None


class SuggestEnvelope(SuggestResponse):
    meta: SuggestMeta


# ---- what we ask the LLM to return (merchant facts are filled from tool results, not trusted from the LLM)
class LLMPick(BaseModel):
    merchant_id: str
    reason: str
    confidence: float = 0.6

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp(cls, v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.6
        if v > 1:  # some models answer 0-100
            v = v / 100
        return min(max(v, 0.0), 1.0)

    @field_validator("reason", mode="before")
    @classmethod
    def _trim(cls, v):
        v = " ".join(str(v or "").split())
        return v if len(v) <= 140 else v[:137].rstrip() + "..."


class LLMAnswer(BaseModel):
    suggestions: list[LLMPick]
    chips: list[str] = []
    backups: list[str] = []
    headline: str = "Next stop, just a short walk away"

    @field_validator("headline", mode="before")
    @classmethod
    def _trim(cls, v):
        v = " ".join(str(v or "").split()) or "Next stop, just a short walk away"
        return v if len(v) <= 100 else v[:97].rstrip() + "..."

"""Padosi "Next stop?" agent  (Pay -> Choose -> Match -> Prove: this is Choose + Match).

Pipeline per request:
  1. Gather (search service, deterministic): chips from GET /categories/next (prior-ordered, only categories with an
     eligible partner), candidates from POST /search for those chips (enrolled, open now AND on arrival, owner rules,
     exclusions), arrival-time busyness/closing time, and the customer's own Padosi history.
  2. Judge (LLM, any OpenAI-compatible endpoint): sees chips + candidates (+ may call search_nearby to refine, <= 3
     calls), ranks up to 2 partners per chip and writes the card copy.
  3. Fuse + ground: final pick per chip = partner-fit score (distance, quiet on arrival, live busy/quiet fit, rating,
     perk, customer history) + a bonus for the LLM's choice. Only merchants returned by search are ever shown;
     facts come from search, never from the LLM; invented perks are rewritten; never padded.
  If the LLM is unavailable or returns garbage, step 2 is skipped (same ranking, template copy).
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import openai

from . import config, llm, search_client
from .habits import Habits
from .habits import habits as habits_for
from .profile import Profile, history
from .schemas import Chip, LLMAnswer, SuggestEnvelope, SuggestMeta, SuggestRequest, Suggestion
from .timeutil import daypart, parse_at

log = logging.getLogger("padosi.agent")
_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="padosi-io")

CATEGORIES = ["restaurant", "quick_bites", "cafe", "chai", "dessert", "bakery", "bar", "beverages"]
LABELS = {"restaurant": "Meal", "quick_bites": "Quick bites", "cafe": "Cafe", "chai": "Chai", "dessert": "Dessert",
          "bakery": "Bakery", "bar": "Drinks", "beverages": "Juice & shakes"}
# P(next category | category just paid at) - same priors as the seed simulation / search /categories/next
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
QUIET = 0.35  # busyness below this = "no wait"

TOOL = {
    "type": "function",
    "function": {
        "name": "search_nearby",
        "description": ("Search open Padosi partner merchants within walking distance of the customer (location, paid "
                        "merchant, time, owner rules and exclusions are applied automatically). Use it only to refine, "
                        "e.g. for something the customer asked for or a category missing from the candidates."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Free text, e.g. 'kulfi', 'quiet cafe to work', 'cutting chai'."},
                "categories": {"type": "array", "items": {"type": "string", "enum": CATEGORIES}},
                "top_k": {"type": "integer", "minimum": 3, "maximum": 15},
            },
            "additionalProperties": False,
        },
    },
}

SYSTEM = """You are Padosi, the "Next stop?" assistant on the Paytm payment-success screen in Mumbai. The customer
JUST paid at a merchant; Padosi partners (nearby merchants in the network) refer customers to each other with a
small perk. You get the category chips the app will show and the eligible partner candidates for each chip
(already filtered: open now and when the customer arrives, within walking distance, owner rules applied).

Your job: for EACH chip, pick the best candidate for this customer and write its card line. Think like the
customer standing at the counter with their phone:
- Walking: every extra minute hurts; under 3 min is great.
- No queue when they get there: prefer low busy_on_arrival (0 = empty, 1 = that place's peak).
- Will it still be open: avoid closes_in_min under 30.
- Fit with what they just had (e.g. biryani -> kulfi/falooda, coffee -> pastry) using cuisines and name.
- A perk_text is a nice plus (standard_perk = generic Padosi perk, mention it lightly). Rating breaks ties. visited_before = they liked it last time.
- agent_rank is our data-driven order inside the chip (1 = best on distance + quietness); overrule it only with
  a concrete reason.
Only call search_nearby if the customer asked for something the candidates don't cover. Max 2 calls.

Rules: only merchant_ids from the candidates or your search results; never invent places, perks or facts.
Perk: mention it only if perk_text is present, as given; never call it a discount / % off / cashback.
Card line is shown to the customer: talk to them, never about your ranking or other candidates.
It is max ~75 chars, warm, specific, English or light Hinglish, mention walk time. Never show numbers like
busyness scores, never say anything negative about a place. Say "no wait right now" only if busy_on_arrival < 0.35.
Do not start with the place name (the card shows it). Under 1 min walk = "right next door". Base the food
line on THIS place's cuisines and what they just paid for; quote perk_text exactly.
"""

_KEEP = ("merchant_id", "name", "category", "cuisines", "walk_min", "rating", "perk_text", "avg_ticket_inr", "veg")
_PERK_WORDS = re.compile(r"\bfree\b|\bperk|complimentary|\bon the house\b|\bbonus\b", re.I)
_SCORE_IN_PARENS = re.compile(r"\s*\(\s*(?:busy(?:ness)?[^)]*?)?\d?\.\d+\s*\)")
_NEGATIVE = re.compile(r"\b(?:busy|busier|busiest|busyness|crowd\w*|packed|peak|queue|rush)\b|\b(?:but|though|alternative|agent_rank|score)\b", re.I)
_OK_PHRASES = re.compile(r"\bno (?:wait|queue|rush|crowd)\b|\bnot (?:busy|crowded)\b|\bbeat the rush\b", re.I)
# headline copy guard: which category a headline talks about (it must be the first card's)
_HEADLINE_WORDS = {c: re.compile(rx, re.I) for c, rx in {
    "dessert": r"\bsweet|\bdesserts?\b|kulfi|ice[- ]?cream|falooda|mithai|gelato|sundae",
    "chai": r"\bchai\b|\bteas?\b|cutting",
    "cafe": r"\bcoffee|\bcaf[eé]s?\b|latte|espresso|cappuccino|brew",
    "bakery": r"\bbaker(?:y|ies)\b|\bbakes?\b|pastr(?:y|ies)|\bcakes?\b|\bbread|cookies?|croissant|\bpuffs?\b",
    "bar": r"\bbars?\b|\bbeers?\b|cocktails?|\bpints?\b",
    "beverages": r"\bjuices?\b|shakes?\b|smoothies?|cold drinks?|\bsoda\b",
    "quick_bites": r"\bsnacks?\b|\bbites?\b|chaat|vada ?pav|sandwich|\bfrankie|\brolls?\b",
    "restaurant": r"\brestaurants?\b|full meal|proper meal|\bdine\b|\bthali",
}.items()}
_HEADLINE_LEAD = {"dessert": "Something sweet next?", "chai": "Chai break?", "cafe": "Coffee next?",
                  "bakery": "Fresh bakes next?", "bar": "Drinks next?", "beverages": "Juice or a shake?",
                  "quick_bites": "Quick bite next?", "restaurant": "Still hungry?"}
_DISCOUNT_WORDS = re.compile(r"discount|%|\bcashback\b|\b\d+\s*(?:rs|₹|inr)?\s*off\b|\bflat\s+(?:rs|₹)", re.I)


class Run:
    """State for one /suggest call."""

    def __init__(self, req: SuggestRequest):
        self.req = req
        self.at = parse_at(req.ts)
        self.excluded = {m.strip() for m in req.exclude_merchant_ids if m.strip()}
        self.pool: dict[str, dict] = {}  # merchant_id -> eligible search hit (grounding set)
        self.removed: dict[str, str] = {}  # merchant_id -> why the agent removed it
        self.rules_applied: list[str] = []
        self.chips: list[str] = []
        self.chip_radius: dict[str, int] = {}
        self.chip_prior: dict[str, float] = {}
        self.meta = SuggestMeta(source="fallback", model=config.LLM_MODEL if config.LLM_TOOL_MODE != "off" else None)
        f_paid = _POOL.submit(search_client.get_merchant, req.paid_merchant_id)
        f_hist = _POOL.submit(history)
        # the customer's own payment habits (what they do next after this kind of shop), fetched in parallel
        f_habits = _POOL.submit(habits_for, req.customer_id, self.at.replace(tzinfo=None) if self.at.tzinfo else self.at)
        # chips don't depend on the paid merchant's facts: fetch them at the same time
        self._f_chips = None if req.chosen_category else _POOL.submit(
            search_client.categories_next, req.paid_merchant_id, self.at.isoformat())
        self.paid = f_paid.result() or {}
        h = f_hist.result()
        self.profile: Profile | None = h.profile(req.customer_id, self.at) if h else None
        try:
            self.habits: Habits | None = f_habits.result(timeout=3.5)
        except Exception:  # noqa: BLE001 - habits are a bonus
            self.habits = None
        self.habit_reason: str | None = None
        name = self.paid.get("name") or req.paid_merchant_id
        for r in self.paid.get("referral_rules") or []:  # always show the owner's own words in the app
            if r.get("rule_text"):
                self._add_rule(f'{name}\'s rule: "{r["rule_text"]}"')

    # ---------------------------------------------------------------- rules / eligibility
    def _rule_json(self) -> dict:
        out: dict = {}
        for r in self.paid.get("referral_rules") or []:
            rj = r.get("rule_json")
            if isinstance(rj, str):
                try:
                    rj = json.loads(rj)
                except json.JSONDecodeError:
                    rj = {}
            out.update(rj or {})
        return out

    def _add_rule(self, s: str):
        if s and s not in self.rules_applied and not s.startswith("open_only"):
            self.rules_applied.append(s)

    def why_ineligible(self, h: dict) -> str | None:
        """Agent-side hard constraints (the search applies them too; this is defence in depth)."""
        mid = h["merchant_id"]
        if mid == self.req.paid_merchant_id:
            return "paid_merchant"
        if mid in self.excluded:
            return "excluded"
        if h.get("enrolled") is False:
            return "not_enrolled"
        if h.get("open_now") is False or h.get("open_on_arrival") is False:
            return "closed"
        if h.get("closes_in_min") is not None and h["closes_in_min"] < config.MIN_OPEN_AFTER_ARRIVAL:
            return "closing_soon"
        if self.req.chosen_category and h.get("category") != self.req.chosen_category:
            return "other_category"
        rj = self._rule_json()
        if h.get("category") in rj.get("block_categories", ()):
            return "owner_rule"
        if "allow_categories" in rj and h.get("category") not in rj["allow_categories"]:
            return "owner_rule"
        if (h.get("distance_m") or 0) > rj.get("max_distance_m", 1e9):
            return "owner_rule"
        return None

    # ---------------------------------------------------------------- search
    def search(self, args: dict, by: str = "agent") -> list[dict]:
        body, t0 = self._body(args), time.perf_counter()
        return self._absorb(args, by, search_client.search(body), t0)

    def search_many(self, calls: list[tuple[dict, str]]) -> None:
        """Several searches at once (HTTP in threads, results merged in order on this thread)."""
        if len(calls) <= 1:
            for a, by in calls:
                self.search(a, by)
            return
        t0 = time.perf_counter()
        futs = [(a, by, _POOL.submit(search_client.search, self._body(a))) for a, by in calls]
        for a, by, f in futs:
            self._absorb(a, by, f.result(), t0)

    def _body(self, args: dict) -> dict:
        cats = args.get("categories") or None
        if isinstance(cats, str):
            cats = [cats]
        cats = [c for c in (cats or []) if c in CATEGORIES] or None
        if self.req.chosen_category:
            cats = [self.req.chosen_category]
        body = {
            "lat": self.req.lat, "lon": self.req.lon, "paid_merchant_id": self.req.paid_merchant_id,
            "at": self.at.isoformat(), "radius_m": int(min(max(args.get("radius_m") or 500, 100), 1000)),
            "open_only": True, "enrolled_only": True,
            "query": (args.get("query") or "").strip() or None, "category": cats,
            "exclude_merchant_ids": sorted(self.excluded) or None, "arrive_in_min": config.ARRIVE_IN_MIN,
            "top_k": max(3, min(int(args.get("top_k") or 10), 30)),
        }
        return body

    def _absorb(self, args: dict, by: str, res: dict, t0: float) -> list[dict]:
        kept = []
        for h in res.get("results", []):
            why = self.why_ineligible(h)
            if why:
                self.removed[h["merchant_id"]] = why
                self.pool.pop(h["merchant_id"], None)
            else:
                prev = self.pool.get(h["merchant_id"], {})
                self.pool[h["merchant_id"]] = {**prev, **h}
                kept.append(self.pool[h["merchant_id"]])
        if res.get("paid_merchant"):
            self.paid = {**self.paid, **res["paid_merchant"]}
        for s in res.get("rules_applied", []):
            self._add_rule(s)
        self.meta.referrals_paused = self.meta.referrals_paused or bool(res.get("referrals_paused"))
        self.meta.tool_calls.append({"by": by, "args": {k: v for k, v in args.items() if v not in (None, "", [])},
                                     "n_results": len(res.get("results", [])), "n_eligible": len(kept),
                                     "ms": int((time.perf_counter() - t0) * 1000)})
        return kept

    def lookahead(self):
        """Arrival-time busyness/open state when the search service doesn't return it natively (pre-v1.2)."""
        need = [h for h in self.pool.values() if "busyness_on_arrival" not in h]
        if not need:
            return
        t0 = time.perf_counter()
        arr = self.at + timedelta(minutes=config.ARRIVE_IN_MIN + 3)
        try:
            res = search_client.search({
                "lat": self.req.lat, "lon": self.req.lon, "paid_merchant_id": self.req.paid_merchant_id,
                "at": arr.isoformat(), "radius_m": 500, "open_only": False, "enrolled_only": True,
                "category": sorted({h["category"] for h in need}), "top_k": 50})
        except search_client.SearchError:
            return
        later = {h["merchant_id"]: h for h in res.get("results", [])}
        for h in need:
            x = later.get(h["merchant_id"])
            if x:
                h["busyness_on_arrival"] = x.get("busyness_now")
                h["open_on_arrival"] = x.get("open_now")
        for mid in [m for m, h in self.pool.items() if h.get("open_on_arrival") is False]:
            self.removed[mid] = "closed_on_arrival"
            del self.pool[mid]
        self.meta.tool_calls.append({"by": "lookahead", "args": {"at": arr.isoformat()[:16]},
                                     "n_results": len(later), "ms": int((time.perf_counter() - t0) * 1000)})

    def gather(self):
        """Step 1: chips + candidates, all from the search service."""
        if self.req.chosen_category:
            self.chips = [self.req.chosen_category]
            self.search({"top_k": 10})
        else:
            cn = self._f_chips.result() if self._f_chips else None
            if cn and cn.get("referrals_paused"):
                self.meta.referrals_paused = True
                for s in cn.get("rules_applied", []):
                    self._add_rule(s)
                return
            prior = NEXT_PRIOR.get(self.paid.get("category", ""), {})
            opts = [o for o in (cn or {}).get("options", []) if o["category"] not in self.excluded]
            self.chip_radius = {o["category"]: int(o.get("radius_m") or 500) for o in opts}
            if opts:
                self.chip_prior = {o["category"]: float(o.get("prior") or prior.get(o["category"], 0)) for o in opts}
            else:  # endpoint missing: prior order, filtered by what search returns
                self.chip_prior = dict(prior)
            first: list[tuple[dict, str]] = []
            if self.req.user_query:
                first.append(({"query": self.req.user_query, "top_k": 10}, "agent"))
            near = [c for c in self.chip_prior if self.chip_radius.get(c, 500) <= 500]
            if near or not self.chip_prior:
                first.append(({"categories": near or None, "top_k": 24}, "agent"))
            # chips the search widened beyond 500 m won't be in the near search: fetch them in the same round
            first += [({"categories": [c], "top_k": 5, "radius_m": self.chip_radius[c]}, "agent")
                      for c in list(self.chip_prior)[:3] if self.chip_radius.get(c, 500) > 500]
            self.search_many(first)
            present = {h["category"] for h in self.pool.values()}
            self.search_many([({"categories": [c], "top_k": 5, "radius_m": self.chip_radius.get(c, 500)}, "agent")
                              for c in list(self.chip_prior)[:3] if c not in present])
            if not self.pool:  # nothing from the usual next categories nearby (e.g. BKC): best available anything
                self.search({"top_k": 15}, by="agent_any")
                self.chip_prior = {}
            present = {h["category"] for h in self.pool.values()}
            cur = self.paid.get("category", "")
            hb = self.habits

            def cat_score(c: str) -> float:
                # this customer's own "what next" habit blended with the city-wide prior (habits.py)
                if hb:
                    return hb.score(cur, c, self.chip_prior[c])
                return self.chip_prior[c] + 0.02 * (self.profile.category_share(c) if self.profile else 0)

            order = sorted((c for c in self.chip_prior if c in present), key=lambda c: -cat_score(c))
            if hb and order:
                self.habit_reason = hb.reason(cur, order[0], LABELS)
                self.meta.tool_calls.append({"by": "habits", "args": {"after": cur},
                                             "n_results": hb.payments,
                                             "scores": {c: round(cat_score(c), 3) for c in order[:4]}})
            if self.req.user_query:  # what they asked for comes first
                asked = [h["category"] for h in self.pool.values() if h.get("semantic")]
                asked = sorted(set(asked), key=lambda c: -max(h.get("semantic") or 0 for h in self.pool.values() if h["category"] == c))
                order = list(dict.fromkeys(asked[:1] + order))
            if not order and present:  # nothing from the prior is open: best available categories
                order = sorted(present, key=lambda c: -max(self.fit(h) for h in self.pool.values() if h["category"] == c))
            self.chips = order[:3]
        if not self.meta.referrals_paused:
            self.lookahead()

    # ---------------------------------------------------------------- partner fit
    def fit(self, h: dict) -> float:
        """Customer-experience score of a partner inside its chip (0..~1)."""
        d = float(h.get("distance_m") or 0)
        busy = h.get("busyness_on_arrival", h.get("busyness_now"))
        quiet = 1 - (busy if busy is not None else 0.5)
        s = (0.40 * math.exp(-d / 300) + 0.30 * quiet + 0.10 * float(h.get("fit_now") or 0.25)
             + 0.10 * float(h.get("rating") or 3.5) / 5 + 0.03 * bool(h.get("perk_text") and not h.get("perk_is_default"))
             + 0.30 * (h.get("seed_enrolled") is not False))  # pilot partner first: own perk + pass; others only fill gaps
        closes = h.get("closes_in_min")
        if closes is not None and closes < 30:
            s -= 0.25
        if self.profile:
            if h["merchant_id"] in self.profile.visited:
                s += 0.05
            if h["merchant_id"] in self.profile.ignored_recent:
                s -= 0.05
        return s

    def ranked(self, cat: str | None = None) -> list[dict]:
        hs = [h for h in self.pool.values() if cat is None or h["category"] == cat]
        return sorted(hs, key=lambda h: -self.fit(h))

    # ---------------------------------------------------------------- LLM
    def context_text(self) -> str:
        p, pr = self.paid, self.profile
        lines = [f"Customer just paid at: {p.get('name', self.req.paid_merchant_id)} ({p.get('category', '?')}; "
                 f"cuisines: {p.get('cuisines') or '?'}; locality: {p.get('locality') or '?'})",
                 f"Time: {self.at.strftime('%A %H:%M')} IST ({daypart(self.at)}). They will arrive in about "
                 f"{config.ARRIVE_IN_MIN} min + walk."]
        if self.req.amount_inr:
            lines.append(f"Amount paid: Rs {self.req.amount_inr:.0f}")
        if p.get("busyness_now") is not None:
            lines.append(f"Paid merchant busyness now: {p['busyness_now']:.2f}")
        if self.req.user_query:
            lines.append(f"Customer asked for: {self.req.user_query!r}")
        if pr:
            names = {mid: h["name"] for mid, h in self.pool.items()}
            s = pr.summary(names)
            if s:
                lines.append("Customer history: " + s)
        if self.habit_reason:
            lines.append(f"Payment habit: {self.habit_reason}. That is why this category leads; you may mention it "
                         "briefly in the headline (e.g. 'Coffee after your meal, like usual?').")
        if self.rules_applied:
            lines.append("Owner rules in force: " + "; ".join(self.rules_applied[:4]))
        return "\n".join(lines)

    def candidates_text(self) -> str:
        out = {}
        for c in self.chips:
            items = []
            for i, h in enumerate(self.ranked(c)[:4 if not self.req.chosen_category else 6], 1):
                x = {k: h.get(k) for k in _KEEP if h.get(k) is not None}
                if isinstance(x.get("cuisines"), str):
                    x["cuisines"] = x["cuisines"][:50]
                b = h.get("busyness_on_arrival", h.get("busyness_now"))
                if b is not None:
                    x["busy_on_arrival"] = round(b, 2)
                if h.get("closes_in_min") is not None:
                    x["closes_in_min"] = h["closes_in_min"]
                if h.get("perk_is_default"):
                    x["standard_perk"] = True
                if self.profile and h["merchant_id"] in self.profile.visited:
                    x["visited_before"] = True
                x["agent_rank"] = i
                items.append(x)
            out[c] = items
        return json.dumps({"chips": self.chips, "candidates_by_chip": out}, ensure_ascii=False)

    def _chat(self, *a, **k):
        """LLM call under a total budget for the whole request (LLM_BUDGET_S), else deterministic answer."""
        if not hasattr(self, "_llm_deadline"):
            self._llm_deadline = time.perf_counter() + config.LLM_BUDGET_S
        left = self._llm_deadline - time.perf_counter()
        if left < 1.0:
            raise TimeoutError("LLM budget used up")
        return llm.chat(*a, **k, timeout=min(left, config.LLM_TIMEOUT_S))

    def run_llm(self, use_tools: bool) -> LLMAnswer:
        if self.req.chosen_category:
            task = (f"The customer tapped the {LABELS[self.req.chosen_category]} chip: write cards for your best 3 "
                    "candidates in it, best first.")
        else:
            task = "Write one card per chip, in chip order. Put your second choice for each chip in backups."
        lead = self.req.chosen_category or (self.chips[0] if self.chips else None)
        about = f" about {LABELS.get(lead, lead).lower()} (the first card)" if lead else ""
        out_fmt = ('Now reply with ONLY this JSON object (no other keys, do not repeat the candidates):\n'
                   '{"headline": "<warm line' + about + ', max 55 chars>", '
                   '"suggestions": [{"merchant_id": "...", "reason": "...", '
                   '"confidence": 0.0-1.0}], "backups": ["<merchant_id>", ...]}')
        msgs: list[dict] = [{"role": "system", "content": SYSTEM},
                            {"role": "user", "content": self.context_text() + "\n\nCandidates:\n" + self.candidates_text()
                             + "\n\n" + task + "\n" + out_fmt}]
        calls = 0
        for _turn in range(4):
            can_call = use_tools and calls < min(2, config.MAX_TOOL_CALLS)
            if use_tools:
                resp = self._chat(msgs, tools=[TOOL], tool_choice="auto" if can_call else "none")
            else:
                resp = self._chat(msgs, json_mode=True)
            m = resp.choices[0].message
            if use_tools and m.tool_calls and can_call:
                msgs.append({"role": "assistant", "content": m.content or "",
                             "tool_calls": [tc.model_dump(exclude_none=True) for tc in m.tool_calls]})
                for tc in m.tool_calls:
                    if tc.function.name != "search_nearby" or calls >= 2:
                        out: Any = {"error": "not available; answer with the candidates you have"}
                    else:
                        calls += 1
                        try:
                            args = json.loads(tc.function.arguments or "{}")
                            kept = self.search(args if isinstance(args, dict) else {}, by="llm")
                            out = {"results": [{**{k: h.get(k) for k in _KEEP if h.get(k) is not None},
                                                "busy_now": h.get("busyness_now")} for h in kept[:10]]}
                        except (json.JSONDecodeError, search_client.SearchError) as e:
                            out = {"error": str(e)[:200]}
                    msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(out, ensure_ascii=False)})
                continue
            try:
                return LLMAnswer.model_validate(llm.extract_json(m.content))
            except Exception as e:  # noqa: BLE001 - one repair attempt
                msgs += [{"role": "assistant", "content": m.content or ""},
                         {"role": "user", "content": f"That was not valid ({str(e)[:120]}). Reply with ONLY the JSON object."}]
                resp = self._chat(msgs, tools=[TOOL], tool_choice="none") if use_tools else self._chat(msgs, json_mode=True)
                return LLMAnswer.model_validate(llm.extract_json(resp.choices[0].message.content))
        raise RuntimeError("LLM loop did not converge")

    # ---------------------------------------------------------------- fuse + ground
    def template_reason(self, h: dict) -> str:
        w = h.get("walk_min")
        bits = ["right next door" if isinstance(w, (int, float)) and w < 1 else
                f"{w:.0f} min walk" if isinstance(w, (int, float)) else "close by"]
        b = h.get("busyness_on_arrival", h.get("busyness_now"))
        if b is not None and b < QUIET:
            bits.append("no wait right now")
        elif h.get("rating"):
            bits.append(f"rated {h['rating']}")
        if self.profile and h["merchant_id"] in self.profile.visited:
            bits.append("you liked it last time")
        if h.get("perk_text"):
            bits.append(h["perk_text"])
        return (f"{LABELS.get(h['category'], h['category'])} stop - " + ", ".join(bits))[:140]

    def clean_reason(self, reason: str, h: dict) -> str:
        """Never let the LLM invent a perk or call a perk a discount."""
        reason = _SCORE_IN_PARENS.sub("", reason).strip()
        if reason.lower().startswith(h["name"].lower()):
            reason = reason[len(h["name"]):].lstrip(" :-,–—").strip()
            reason = re.sub(r"^(?:is|are)\s+", "", reason, flags=re.I)
            reason = reason[:1].upper() + reason[1:]
        w = h.get("walk_min")
        if isinstance(w, (int, float)) and w >= 2 and re.search(r"next door|right here|steps away|around the corner", reason, re.I):
            self.meta.reasons_replaced += 1  # claims "next door" for a real walk
            return self.template_reason(h)
        reason = re.sub(r"\b0(?:\.\d)? min walk", "right next door", reason)
        perk = (h.get("perk_text") or "").lower()
        if perk and _PERK_WORDS.search(reason) and perk not in reason.lower():
            # mentions a perk but not this place's real one -> wrong perk
            self.meta.reasons_replaced += 1
            return self.template_reason(h)
        bad = ((not h.get("perk_text") and _PERK_WORDS.search(reason)) or _DISCOUNT_WORDS.search(reason)
               or _NEGATIVE.search(_OK_PHRASES.sub("", reason)))
        if bad or not reason.strip():
            self.meta.reasons_replaced += bool(reason.strip())
            return self.template_reason(h)
        return reason

    def to_suggestion(self, h: dict, reason: str, conf: float) -> Suggestion:
        b = h.get("busyness_on_arrival", h.get("busyness_now"))
        return Suggestion(merchant_id=h["merchant_id"], name=h["name"], category=h["category"],
                          walk_min=h.get("walk_min"), distance_m=h.get("distance_m"), perk_text=h.get("perk_text"),
                          busyness_now=round(b, 2) if isinstance(b, (int, float)) else None,
                          reason=reason if len(reason) <= 140 else reason[:137].rstrip() + "...", confidence=round(min(max(conf, 0), 1), 2),
                          perk_is_default=bool(h.get("perk_is_default")),
                          pass_ready=h.get("enrolled") is not False and h.get("seed_enrolled", True) is not False)

    def select(self, ans: LLMAnswer | None) -> list[Suggestion]:
        # LLM picks: validate, group by category with rank
        llm_rank: dict[str, int] = {}
        llm_pick: dict[str, Any] = {}
        per_cat: dict[str, int] = {}
        for p in (ans.suggestions if ans else []):
            mid = p.merchant_id.strip()
            if mid not in self.pool:
                self.meta.dropped.append({"merchant_id": mid, "why": self.removed.get(mid) or "hallucinated"})
                continue
            if mid in llm_pick:
                self.meta.dropped.append({"merchant_id": mid, "why": "duplicate"})
                continue
            c = self.pool[mid]["category"]
            llm_rank[mid] = per_cat.get(c, 0)
            per_cat[c] = per_cat.get(c, 0) + 1
            llm_pick[mid] = p

        for b in (ans.backups if ans else []):
            b = str(b).strip()
            if b in self.pool and b not in llm_rank:
                c = self.pool[b]["category"]
                llm_rank[b] = max(1, per_cat.get(c, 0))
                per_cat[c] = per_cat.get(c, 0) + 1

        def fused(h: dict) -> float:
            r = llm_rank.get(h["merchant_id"])
            bonus = 0 if r is None else config.LLM_PICK_BONUS * (1.0 if r == 0 else 0.5)
            return self.fit(h) + bonus

        cats = self.chips or sorted({h["category"] for h in self.pool.values()})
        by_cat = {c: sorted(self.ranked(c), key=lambda h: -fused(h)) for c in cats}
        order: list[dict] = []
        if self.req.chosen_category:
            order = by_cat.get(self.req.chosen_category, [])[:3]
        else:
            order = [by_cat[c][0] for c in cats if by_cat.get(c)]  # best of each chip, chip order
            rest = sorted((h for c in cats for h in by_cat.get(c, [])[1:]), key=lambda h: -fused(h))
            order = (order + rest)[:3]
        picks = []
        for i, h in enumerate(order):
            p = llm_pick.get(h["merchant_id"])
            if p:
                reason, conf = self.clean_reason(p.reason, h), p.confidence
            else:
                reason, conf = self.template_reason(h), min(0.9, 0.25 + 0.6 * self.fit(h))
                self.meta.filled_from_fallback += bool(ans)
            if picks and not self.req.chosen_category:
                conf = min(conf, picks[-1].confidence)
            picks.append(self.to_suggestion(h, reason, conf))
        return picks

    def headline(self, llm_headline: str | None, picks: list[Suggestion]) -> str:
        """The headline follows the first card: an LLM line that talks about another category (e.g. "something
        sweet" over a chai card), a perk/discount or anything negative is replaced by the first card's template."""
        if not picks or not llm_headline:
            return self.default_headline(picks)
        lead = picks[0].category
        text = llm_headline
        for s in picks:  # names like "Elementaria Bakery Cafe" must not count as food words
            text = re.sub(re.escape(s.name), " ", text, flags=re.I)
        said = {c for c, rx in _HEADLINE_WORDS.items() if rx.search(text)}
        bad = (said - {lead}) or _DISCOUNT_WORDS.search(text) or _PERK_WORDS.search(text)             or _NEGATIVE.search(_OK_PHRASES.sub("", text))
        w = picks[0].walk_min
        if isinstance(w, (int, float)) and w >= 2 and re.search(r"next door|right here|steps away|around the corner", text, re.I):
            bad = True  # "next door" for a real walk
        if bad:
            self.meta.reasons_replaced += 1
            return self.default_headline(picks)
        return llm_headline

    def default_headline(self, picks: list[Suggestion]) -> str:
        name = self.paid.get("name") or "your visit"
        if self.meta.referrals_paused:
            return f"All done! Thanks for visiting {name}"[:100]
        if not picks:
            if self.req.chosen_category:
                return f"No {LABELS[self.req.chosen_category].lower()} partner open nearby right now - see you next time!"[:100]
            return "That's all for now - thanks, see you again soon!"
        w, lead = picks[0].walk_min, _HEADLINE_LEAD.get(picks[0].category, "Next stop?")
        if w is None or w < 1:
            return f"{lead} {picks[0].name} is right around the corner"[:100]
        return f"{lead} {picks[0].name} is {w:.0f} min away"[:100]


_ENDPOINT_DOWN = (TimeoutError, openai.APITimeoutError, openai.APIConnectionError, openai.AuthenticationError, openai.PermissionDeniedError,
                  openai.NotFoundError, openai.RateLimitError)


def _err(run: Run, e: Exception, prefix: str = ""):
    msg = f"{prefix}{type(e).__name__}: {str(e)[:200]}"
    run.meta.error = f"{run.meta.error} | {msg}" if run.meta.error else msg


def suggest(req: SuggestRequest) -> SuggestEnvelope:
    t0 = time.perf_counter()
    run = Run(req)
    try:
        run.gather()
    except search_client.SearchError as e:
        _err(run, e)
    ans: LLMAnswer | None = None
    mode = config.LLM_TOOL_MODE
    if run.pool and mode != "off":
        try:
            tools_ok = bool(req.user_query) or not config.LLM_TOOLS_ONLY_FOR_QUERY
            if mode in ("auto", "tools") and tools_ok:
                try:
                    ans = run.run_llm(use_tools=True)
                    run.meta.source = "llm_tools"
                except Exception as e:  # noqa: BLE001
                    if mode == "tools" or isinstance(e, _ENDPOINT_DOWN):
                        raise
                    log.warning("tool mode failed (%s), trying JSON mode", e)
                    _err(run, e, "tools: ")
                    ans = run.run_llm(use_tools=False)
                    run.meta.source = "llm_json"
            else:
                ans = run.run_llm(use_tools=False)
                run.meta.source = "llm_json"
        except Exception as e:  # noqa: BLE001 - LLM failure -> same ranking, template copy
            log.warning("LLM failed, deterministic: %s", e)
            _err(run, e)
            ans, run.meta.source = None, "fallback"
    picks = run.select(ans)
    chips = list(run.chips) if picks else []
    if picks and not req.chosen_category:  # every card's category is a chip
        chips = list(dict.fromkeys(chips + [s.category for s in picks]))[:max(3, len({s.category for s in picks}))]
    # drop our own "X's rule: ..." line when the search service already echoed that rule text
    texts = [r.get("rule_text", "") for r in run.paid.get("referral_rules") or []]
    echoed = {t for t in texts if t and any(t in s and "'s rule:" not in s for s in run.rules_applied)}
    run.rules_applied = [s for s in run.rules_applied if not ("'s rule:" in s and any(t in s for t in echoed))]
    if run.excluded:
        run._add_rule(f"skipped {len(run.excluded)} partner(s) the customer can't use (closed / sold out / declined)")
    removed: dict[str, int] = {}
    for why in run.removed.values():
        removed[why] = removed.get(why, 0) + 1
    run.meta.filtered = removed
    run.meta.candidates_seen = len(run.pool)
    run.meta.paid_merchant = {k: run.paid.get(k) for k in ("merchant_id", "name", "category", "locality", "lane_id")} if run.paid else None
    run.meta.latency_ms = int((time.perf_counter() - t0) * 1000)
    headline = run.headline(ans.headline if ans else None, picks)
    return SuggestEnvelope(
        suggestions=picks, headline=headline,
        chips=[Chip(category=c, label=LABELS.get(c, c)) for c in chips],
        rules_applied=run.rules_applied[:8], pass_ready=bool(picks) and picks[0].pass_ready,
        partner_merchant_id=picks[0].merchant_id if picks else None, meta=run.meta)

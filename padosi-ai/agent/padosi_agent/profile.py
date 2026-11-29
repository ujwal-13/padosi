"""Customer's own Padosi history: what they tapped before, which partners they actually visited or ignored.

Source: seed next_stop_prompts.csv + passes.csv (in production the backend would pass this in). Only events strictly
before the payment time are used, so replaying past payments in the eval can't peek at the answer.
"""
from __future__ import annotations

import bisect
import csv
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache

from . import config


@dataclass
class Profile:
    prompts: int = 0
    skips: int = 0
    chose: Counter = field(default_factory=Counter)  # category -> times tapped
    visited: Counter = field(default_factory=Counter)  # partner -> passes redeemed
    ignored_recent: set = field(default_factory=set)  # partners whose pass expired in the last 7 days

    @property
    def skip_rate(self) -> float | None:
        return self.skips / self.prompts if self.prompts else None

    def category_share(self, cat: str) -> float:
        n = sum(self.chose.values())
        return self.chose[cat] / n if n else 0.0

    def summary(self, names: dict[str, str]) -> str | None:
        if not self.prompts:
            return None
        bits = [f"seen {self.prompts} next-stop prompts, skipped {self.skips}"]
        if self.chose:
            bits.append("usually taps " + ", ".join(f"{c} x{n}" for c, n in self.chose.most_common(3)))
        if self.visited:
            bits.append("went back to " + ", ".join(names.get(m, m) for m, _ in self.visited.most_common(3)))
        if self.ignored_recent:
            bits.append("recently ignored " + ", ".join(names.get(m, m) for m in list(self.ignored_recent)[:3]))
        return "; ".join(bits)


class History:
    def __init__(self):
        self.prompts: dict[str, list[tuple[str, str]]] = {}  # customer -> [(shown_at, choice)] sorted
        self.passes: dict[str, list[tuple[str, str, str]]] = {}  # customer -> [(issued_at, to_merchant, status)]
        with open(config.SEED_DIR / "next_stop_prompts.csv", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                self.prompts.setdefault(r["customer_id"], []).append((r["shown_at"][:19], r["choice"]))
        with open(config.SEED_DIR / "passes.csv", newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                self.passes.setdefault(r["customer_id"], []).append((r["issued_at"][:19], r["to_merchant_id"], r["status"]))
        for d in (self.prompts, self.passes):
            for v in d.values():
                v.sort()

    def profile(self, customer_id: str | None, before: datetime) -> Profile | None:
        if not customer_id or (customer_id not in self.prompts and customer_id not in self.passes):
            return None
        cut = before.strftime("%Y-%m-%d %H:%M:%S")
        p = Profile()
        pr = self.prompts.get(customer_id, [])
        for _, choice in pr[:bisect.bisect_left(pr, (cut,))]:
            p.prompts += 1
            if choice == "skip":
                p.skips += 1
            else:
                p.chose[choice] += 1
        ps = self.passes.get(customer_id, [])
        week_ago = (before - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        for issued, to, status in ps[:bisect.bisect_left(ps, (cut,))]:
            if status == "redeemed":
                p.visited[to] += 1
            elif issued >= week_ago:
                p.ignored_recent.add(to)
        p.ignored_recent -= set(p.visited)
        return p


@lru_cache(maxsize=1)
def history() -> History | None:
    try:
        return History()
    except OSError:
        return None

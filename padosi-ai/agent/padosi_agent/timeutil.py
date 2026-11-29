from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def parse_at(s: str | None) -> datetime:
    """ISO8601 -> IST-aware datetime. Naive = IST. None/'' = now."""
    if not s:
        return datetime.now(IST)
    dt = datetime.fromisoformat(str(s).replace("Z", "+00:00").replace(" ", "T", 1))
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)


def daypart(dt: datetime) -> str:
    h = dt.hour
    if 5 <= h < 11: return "morning"
    if 11 <= h < 15: return "lunch time"
    if 15 <= h < 18: return "afternoon / chai time"
    if 18 <= h < 23: return "evening / dinner time"
    return "late night"

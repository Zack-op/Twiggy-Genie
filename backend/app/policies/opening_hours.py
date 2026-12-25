"""Evaluate restaurant hours in the specified India timezone."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

INDIA_TZ = ZoneInfo("Asia/Kolkata")


def is_restaurant_open(opens_at: time, closes_at: time, now: datetime) -> bool:
    """Handle normal, overnight, and generator-marked 24-hour windows consistently."""
    if opens_at == time(0, 0) and closes_at == time(23, 59):
        return True
    local_time = now.astimezone(INDIA_TZ).time().replace(tzinfo=None)
    if opens_at == closes_at:
        return False
    if opens_at < closes_at:
        return opens_at <= local_time < closes_at
    return local_time >= opens_at or local_time < closes_at

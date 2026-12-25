"""Provide UTC time through a tiny seam that tests can replace."""

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Return an aware UTC timestamp for persisted expiries and lifecycle deadlines."""
    return datetime.now(timezone.utc)

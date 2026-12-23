"""Time helpers.

All timestamps stored in the database are naive UTC datetimes. Keeping them
naive makes SQLite and PostgreSQL behave identically; presentation layers add
the ``Z`` suffix when serialising.
"""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Return the current UTC time as a naive datetime."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def isoformat_utc(value: datetime | None) -> str | None:
    """Serialise a naive-UTC datetime as an ISO-8601 string with ``Z``."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="seconds") + "Z"


def as_utc(value: datetime) -> datetime:
    """Normalise any datetime to naive UTC for comparisons."""
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value

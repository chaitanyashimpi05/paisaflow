"""Fixed-window rate limiting stored in Postgres (no Redis needed).

Each attempt adds 1 to the counter for (key, current window). Over the limit → 429.

Important: counters are committed in their OWN database session, separate from the real work.
If the login or transfer then fails and rolls back, the attempt still counts. Otherwise
an attacker's failed attempts would erase themselves.
"""

import hashlib

from sqlalchemy import text

from app.core.db import get_sessionmaker
from app.core.errors import AppError

# Start of the current window, e.g. 12:05:00 for a 60-second window at 12:05:37.
_WINDOW_START = "to_timestamp(floor(extract(epoch FROM clock_timestamp()) / :win) * :win)"

_RECORD_SQL = text(
    f"""
    INSERT INTO rate_limit_buckets (key, window_start, count)
    VALUES (:key, {_WINDOW_START}, 1)
    ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limit_buckets.count + 1
    RETURNING count,
              GREATEST(1, ceil(extract(epoch FROM window_start + make_interval(secs => :win) - clock_timestamp())))::int
    """
)

_PEEK_SQL = text(f"SELECT count FROM rate_limit_buckets WHERE key = :key AND window_start = {_WINDOW_START}")

# Every window is at most an hour, so rows older than a day are dead. Each call removes up to 100 of them
# (any key), using the window_start index. SKIP LOCKED: two requests never wait on each other to clean up.
_CLEANUP_SQL = text(
    """
    DELETE FROM rate_limit_buckets
    WHERE ctid IN (
        SELECT ctid FROM rate_limit_buckets
        WHERE window_start < clock_timestamp() - interval '1 day'
        LIMIT 100
        FOR UPDATE SKIP LOCKED
    )
    """
)


def rate_key(*parts: str) -> str:
    """Hash the parts (they can include an email or IP), so no personal data is stored in this table."""
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]


def too_many(retry_after: int) -> AppError:
    return AppError(
        429,
        "RATE_LIMITED",
        "Too many attempts. Please wait a little and try again.",
        details={"retry_after_seconds": retry_after},
        headers={"Retry-After": str(retry_after)},
    )


def record(scope: str, key: str, window_seconds: int) -> tuple[int, int]:
    """Count one event and commit it immediately. Returns (count in this window, seconds until the window ends)."""
    with get_sessionmaker()() as session:
        count, retry_after = session.execute(_RECORD_SQL, {"key": f"{scope}:{key}", "win": window_seconds}).one()
        session.execute(_CLEANUP_SQL)
        session.commit()
    return count, retry_after


def peek(scope: str, key: str, window_seconds: int) -> int:
    """Read the current window's count without changing it."""
    with get_sessionmaker()() as session:
        return session.scalar(_PEEK_SQL, {"key": f"{scope}:{key}", "win": window_seconds}) or 0


def hit(scope: str, key: str, limit: int, window_seconds: int) -> None:
    """Count one attempt. Raises 429 RATE_LIMITED if this key is over `limit` in the current window."""
    count, retry_after = record(scope, key, window_seconds)
    if count > limit:
        raise too_many(retry_after)

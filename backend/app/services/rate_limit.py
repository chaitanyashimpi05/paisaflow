"""Fixed-window rate limiting stored in Postgres (no Redis needed).

Each call adds 1 to the counter for (key, current window). Over the limit → 429.

Important: the counter is committed in its OWN database session, before the real work starts.
If the login or transfer then fails and rolls back, the attempt still counts. Otherwise
an attacker's failed attempts would erase themselves.
"""

import hashlib

from sqlalchemy import text

from app.core.db import get_sessionmaker
from app.core.errors import AppError

_HIT_SQL = text(
    """
    WITH w AS (
        SELECT to_timestamp(floor(extract(epoch FROM clock_timestamp()) / :win) * :win) AS window_start
    )
    INSERT INTO rate_limit_buckets (key, window_start, count)
    SELECT :key, window_start, 1 FROM w
    ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limit_buckets.count + 1
    RETURNING count,
              GREATEST(1, ceil(extract(epoch FROM window_start + make_interval(secs => :win) - clock_timestamp())))::int
    """
)

# Old windows for this key are useless; delete them as we go so the table stays small.
_CLEANUP_SQL = text(
    "DELETE FROM rate_limit_buckets WHERE key = :key AND window_start < clock_timestamp() - make_interval(secs => :win)"
)


def rate_key(*parts: str) -> str:
    """Hash the parts (they can include an email or IP), so no personal data is stored in this table."""
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]


def hit(scope: str, key: str, limit: int, window_seconds: int) -> None:
    """Count one attempt. Raises 429 RATE_LIMITED if this key is over `limit` in the current window."""
    full_key = f"{scope}:{key}"
    with get_sessionmaker()() as session:
        count, retry_after = session.execute(_HIT_SQL, {"key": full_key, "win": window_seconds}).one()
        session.execute(_CLEANUP_SQL, {"key": full_key, "win": window_seconds})
        session.commit()
    if count > limit:
        raise AppError(
            429,
            "RATE_LIMITED",
            "Too many attempts. Please wait a little and try again.",
            details={"retry_after_seconds": retry_after},
            headers={"Retry-After": str(retry_after)},
        )

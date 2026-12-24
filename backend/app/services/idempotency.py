"""Idempotency keys (Rule 6): the same request sent twice moves money only once.

The client sends an `Idempotency-Key` header (a random UUID it generates once per "Send" click,
and reuses on every retry of that click). We store the key and a hash of the request on the
transaction row itself, so the key and the money movement commit together or not at all.

  same key + same details      -> return the original transaction, move no money
  same key + different details -> 409 IDEMPOTENCY_KEY_REUSED, move no money
"""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Transaction


def request_hash(**details: object) -> str:
    """A stable fingerprint of what the client asked for (key order doesn't matter)."""
    canonical = json.dumps(details, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def find_previous(db: Session, user_id: int, key: str, req_hash: str) -> Transaction | None:
    """The transaction this key already produced, if any. Raises 409 if it was for a different request."""
    existing = db.scalar(
        select(Transaction).where(Transaction.initiated_by_user_id == user_id, Transaction.idempotency_key == key)
    )
    if existing is not None and existing.request_hash != req_hash:
        raise AppError(
            409,
            "IDEMPOTENCY_KEY_REUSED",
            "This request ID was already used for a different payment. Start a new payment instead.",
        )
    return existing

"""Fraud rules. They FLAG transfers for an admin to review; they never block them.

check_transfer() runs inside the transfer's own DB transaction, after the ledger lines are written
and before COMMIT. So a transfer and its alerts are saved together or not at all: a rolled-back
transfer can never leave behind an alert, and a committed one can never be missing its alerts.

The user is not told that a transfer was flagged. Telling them would teach a fraudster where the
thresholds are.
"""

import logging
from datetime import timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import FraudAlert, Transaction

logger = logging.getLogger("paisaflow.fraud")


def check_transfer(db: Session, *, txn_id: int, sender_wallet_id: int, receiver_wallet_id: int, amount_paise: int) -> list[str]:
    """Run every rule against a transfer that is already inserted (but not committed). Returns the reasons flagged."""
    s = get_settings()
    reasons: list[str] = []

    # velocity: lots of transfers in a short time (typical of a stolen account being emptied).
    # The count includes this transfer, which is already inserted. now() is the start time of the DB
    # transaction; this transfer's created_at (clock_timestamp(), taken later in the same transaction) is
    # never earlier, so it is always inside the window. The sender's wallet is locked, so two
    # transfers from one sender can't both count "4 before me" at the same moment.
    recent = db.scalar(
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.type == "transfer",
            Transaction.sender_wallet_id == sender_wallet_id,
            Transaction.created_at > func.now() - timedelta(seconds=s.fraud_velocity_window_seconds),
        )
    )
    if recent >= s.fraud_velocity_count:
        reasons.append("velocity")

    # large_amount: one big payment.
    if amount_paise >= s.fraud_large_amount_paise:
        reasons.append("large_amount")

    # large_new_receiver: a sizeable payment to someone this sender has never paid before.
    # "id <> txn_id" matters: this transfer is already in the table, and without the exclusion it
    # would count as its own "earlier transfer", so this rule would never fire.
    if amount_paise >= s.fraud_new_receiver_amount_paise:
        paid_before = db.scalar(
            select(
                exists().where(
                    Transaction.type == "transfer",
                    Transaction.sender_wallet_id == sender_wallet_id,
                    Transaction.receiver_wallet_id == receiver_wallet_id,
                    Transaction.id != txn_id,
                )
            )
        )
        if not paid_before:
            reasons.append("large_new_receiver")

    if reasons:
        db.add_all([FraudAlert(transaction_id=txn_id, reason=r) for r in reasons])
        db.flush()
        logger.info("fraud_flagged", extra={"fields": {"txn_id": txn_id, "reasons": reasons}})
    return reasons

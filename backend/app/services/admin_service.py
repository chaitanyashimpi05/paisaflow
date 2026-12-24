"""Admin features: the fraud-alert review queue and the system-wide money check.

Every function here assumes the caller is already an admin (the route uses require_admin).
"""

import logging

from sqlalchemy import func, select, text, tuple_, update
from sqlalchemy.orm import Session, aliased

from app.core.errors import AppError
from app.models import FraudAlert, Transaction, User, Wallet
from app.schemas.admin import AlertTransaction, FraudAlertOut, Person, StatsOut

logger = logging.getLogger("paisaflow.admin")

_SenderWallet, _ReceiverWallet = aliased(Wallet), aliased(Wallet)
_Sender, _Receiver, _Reviewer = aliased(User), aliased(User), aliased(User)


def _alert_query():
    # Alerts only exist for transfers, and both sides of a transfer are user wallets, so inner joins are right.
    return (
        select(FraudAlert, Transaction, _Sender, _Receiver, _Reviewer)
        .join(Transaction, Transaction.id == FraudAlert.transaction_id)
        .join(_SenderWallet, _SenderWallet.id == Transaction.sender_wallet_id)
        .join(_Sender, _Sender.id == _SenderWallet.user_id)
        .join(_ReceiverWallet, _ReceiverWallet.id == Transaction.receiver_wallet_id)
        .join(_Receiver, _Receiver.id == _ReceiverWallet.user_id)
        .outerjoin(_Reviewer, _Reviewer.id == FraudAlert.reviewed_by)
    )


def _to_out(row) -> FraudAlertOut:
    alert, txn, sender, receiver, reviewer = row
    return FraudAlertOut(
        id=alert.id,
        reason=alert.reason,
        status=alert.status,
        created_at=alert.created_at,
        reviewed_at=alert.reviewed_at,
        reviewed_by=Person(name=reviewer.name, email=reviewer.email) if reviewer else None,
        transaction=AlertTransaction(
            id=txn.public_id,
            amount_paise=txn.amount_paise,
            note=txn.note,
            created_at=txn.created_at,
            sender=Person(name=sender.name, email=sender.email),
            receiver=Person(name=receiver.name, email=receiver.email),
        ),
    )


def _not_found() -> AppError:
    return AppError(404, "ALERT_NOT_FOUND", "That alert doesn't exist.")


def list_alerts(db: Session, *, status: str | None, limit: int, cursor: str | None) -> tuple[list[FraudAlertOut], str | None]:
    """Newest first, keyset-paginated. The cursor is the id of the last alert on the previous page."""
    stmt = _alert_query().order_by(FraudAlert.created_at.desc(), FraudAlert.id.desc())
    if status:
        stmt = stmt.where(FraudAlert.status == status)
    if cursor:
        # Range-check before querying: a 20-digit number parses fine in Python but overflows Postgres bigint.
        after_id = int(cursor) if cursor.isascii() and cursor.isdigit() else 0
        after = db.get(FraudAlert, after_id) if 1 <= after_id <= 2**63 - 1 else None
        if after is None:
            raise AppError(400, "INVALID_CURSOR", "That page link is invalid. Go back to the first page.")
        stmt = stmt.where(tuple_(FraudAlert.created_at, FraudAlert.id) < tuple_(after.created_at, after.id))
    rows = db.execute(stmt.limit(limit + 1)).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    return [_to_out(r) for r in rows], (str(rows[-1][0].id) if has_more else None)


def review_alert(db: Session, *, alert_id: int, admin_id: int) -> FraudAlertOut:
    """Mark an alert reviewed. Safe to repeat: a second review changes nothing and keeps the first reviewer.

    The UPDATE only matches an OPEN alert, so two admins clicking at the same moment can't both "win";
    the database decides, and the loser just gets the already-reviewed alert back.

    Separation of duties: an admin is also a normal user with a wallet, so they may not review an alert
    on a transfer they sent or received. Otherwise they could quietly clear their own suspicious payment.
    """
    row = db.execute(_alert_query().where(FraudAlert.id == alert_id)).first()
    if row is None:
        raise _not_found()
    _, _, sender, receiver, _ = row
    if admin_id in (sender.id, receiver.id):
        logger.warning("fraud_alert_self_review_refused", extra={"fields": {"alert_id": alert_id, "admin_id": admin_id}})
        raise AppError(403, "SELF_REVIEW", "Another admin has to review alerts on your own transfers.")

    reviewed_now = db.execute(
        update(FraudAlert)
        .where(FraudAlert.id == alert_id, FraudAlert.status == "open")
        .values(status="reviewed", reviewed_by=admin_id, reviewed_at=func.now())
        .returning(FraudAlert.id)
    ).scalar_one_or_none()
    db.commit()
    row = db.execute(_alert_query().where(FraudAlert.id == alert_id)).one()  # alerts are never deleted
    if reviewed_now is not None:
        # An audit line: who reviewed what, and when (the log timestamp).
        logger.info("fraud_alert_reviewed", extra={"fields": {"alert_id": alert_id, "admin_id": admin_id}})
    return _to_out(row)


# One statement = one consistent snapshot, so the numbers can't disagree because a transfer
# committed halfway through the calculation.
_STATS_SQL = text(
    """
    WITH ledger_per_wallet AS (
        SELECT wallet_id, SUM(amount_paise) AS total FROM ledger_entries GROUP BY wallet_id
    )
    SELECT
        (SELECT count(*) FROM users)                                                    AS users,
        (SELECT count(*) FROM transactions)                                             AS transactions,
        (SELECT count(*) FROM fraud_alerts WHERE status = 'open')                       AS open_alerts,
        (SELECT COALESCE(SUM(balance_paise), 0)::bigint FROM wallets WHERE NOT is_system) AS total_user_balance,
        -- COALESCE: if the system wallet were ever missing, report broken books instead of crashing.
        (SELECT EXISTS (SELECT 1 FROM wallets WHERE is_system))                          AS has_system_wallet,
        (SELECT COALESCE(SUM(balance_paise), 0)::bigint FROM wallets WHERE is_system)     AS system_balance,
        (SELECT COALESCE(SUM(amount_paise), 0)::bigint FROM ledger_entries)             AS ledger_sum,
        (SELECT count(*) FROM wallets w LEFT JOIN ledger_per_wallet l ON l.wallet_id = w.id
          WHERE w.balance_paise <> COALESCE(l.total, 0))                               AS out_of_sync
    """
)


def stats(db: Session) -> StatsOut:
    r = db.execute(_STATS_SQL).one()
    balanced = (
        r.has_system_wallet
        and r.ledger_sum == 0
        and r.out_of_sync == 0
        and r.total_user_balance + r.system_balance == 0
    )
    if not balanced:
        # Money that doesn't add up is never the caller's fault: log it loudly so it gets noticed.
        logger.error(
            "books_out_of_balance",
            extra={"fields": {"ledger_sum": r.ledger_sum, "out_of_sync": r.out_of_sync, "has_system_wallet": r.has_system_wallet}},
        )
    return StatsOut(
        users=r.users,
        transactions=r.transactions,
        open_alerts=r.open_alerts,
        total_user_balance_paise=r.total_user_balance,
        system_wallet_balance_paise=r.system_balance,
        ledger_sum_paise=r.ledger_sum,
        wallets_out_of_sync=r.out_of_sync,
        books_balanced=balanced,
    )

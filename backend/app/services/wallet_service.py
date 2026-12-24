"""Top-ups and transfers: the only code that moves money.

Every money movement follows the same recipe, inside ONE database transaction (Rule 2):

  1. Replay check: has this idempotency key been used already?       (Rule 6)
  2. Lock both wallets, always in ascending id order.                 (Rule 5: no deadlocks)
  3. Insert the transaction row; ON CONFLICT catches a racing duplicate.
  4. Business checks (balance, daily limit) on the LOCKED rows.
  5. Update both balances and write two ledger entries (-x, +x).     (Rule 3)
     Transfers then run the fraud rules (flag only, same transaction).
  6. COMMIT. The deferred DB trigger checks the ledger, and the CHECK
     constraint refuses a negative user balance.                      (Rules 3, 4)

If anything fails before COMMIT, everything rolls back: no half-transfers.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.money import ist_midnight_utc, today_ist
from app.models import LedgerEntry, Transaction, User, Wallet
from app.services import fraud_service, idempotency

logger = logging.getLogger("paisaflow.money")


@dataclass(frozen=True)
class MoneyResult:
    transaction: Transaction
    replayed: bool  # True = this was a retry; the original transaction is returned and no money moved


def wallet_for_user(db: Session, user_id: int) -> Wallet:
    wallet = db.scalar(select(Wallet).where(Wallet.user_id == user_id))
    if wallet is None:  # signup always creates one, so this means corrupted data
        raise RuntimeError(f"user {user_id} has no wallet")
    return wallet


def system_wallet_id(db: Session) -> int:
    return db.scalars(select(Wallet.id).where(Wallet.is_system)).one()


def topped_up_today(db: Session, user_id: int) -> int:
    start = ist_midnight_utc(today_ist())
    # Postgres SUM(bigint) returns NUMERIC (a Python Decimal). Cast back so money stays a plain int of paise.
    return db.scalar(
        select(cast(func.coalesce(func.sum(Transaction.amount_paise), 0), BigInteger)).where(
            Transaction.initiated_by_user_id == user_id,
            Transaction.type == "topup",
            Transaction.created_at >= start,
        )
    )


def _lock_wallets(db: Session, *wallet_ids: int) -> dict[int, Wallet]:
    """SELECT ... FOR UPDATE in ascending id order (Rule 5).

    If transfer A->B locked A then B while B->A locked B then A, each would wait for the other
    forever (a deadlock). Locking in one global order (smallest id first) makes that impossible.

    populate_existing=True is essential. These wallets may already be in the session (loaded before
    the lock), and SQLAlchemy would otherwise hand back that cached copy with a STALE balance,
    letting two parallel transfers both spend the same money (a "lost update").
    """
    rows = db.scalars(
        select(Wallet)
        .where(Wallet.id.in_(wallet_ids))
        .order_by(Wallet.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {w.id: w for w in rows}


def _insert_transaction(db: Session, **values: object) -> int | None:
    """INSERT ... ON CONFLICT DO NOTHING. Returns the new id, or None if this key was taken meanwhile.

    created_at is clock_timestamp() (the time of this INSERT), not the column default now() (the time the
    DB transaction STARTED). We insert while holding the wallet locks, so clock_timestamp() order is the
    order money actually moved in. With now(), a transfer that started first but got the lock second
    would sort before the one it waited for, and the passbook's running balance would look wrong.
    """
    stmt = (
        insert(Transaction)
        .values(**values, created_at=func.clock_timestamp())
        .on_conflict_do_nothing(constraint="uq_transactions_user_idem_key")
        .returning(Transaction.id)
    )
    return db.execute(stmt).scalar_one_or_none()


def _write_ledger(db: Session, txn_id: int, sender: Wallet, receiver: Wallet, amount: int) -> None:
    """Move the money: two balance changes and two ledger lines that sum to zero.

    Both wallets are locked, so the new balances are exactly the running balances after this line.
    """
    sender.balance_paise -= amount
    receiver.balance_paise += amount
    db.add_all(
        [
            LedgerEntry(
                transaction_id=txn_id, wallet_id=sender.id, amount_paise=-amount, balance_after_paise=sender.balance_paise
            ),
            LedgerEntry(
                transaction_id=txn_id, wallet_id=receiver.id, amount_paise=amount, balance_after_paise=receiver.balance_paise
            ),
        ]
    )
    db.flush()  # sends the UPDATEs now, so the CHECK constraint fires here rather than at commit


def _replay_after_race(db: Session, user_id: int, key: str, req_hash: str) -> MoneyResult:
    """Another request with the same key committed while we waited. Return its result."""
    db.rollback()
    previous = idempotency.find_previous(db, user_id, key, req_hash)
    if previous is None:  # can't happen: the conflict proves the row exists
        raise RuntimeError("idempotency conflict without an existing transaction")
    return MoneyResult(previous, replayed=True)


def topup(db: Session, *, user_id: int, amount_paise: int, idempotency_key: str) -> MoneyResult:
    """Add demo money from the system wallet. Limited per user per India-time day."""
    req_hash = idempotency.request_hash(type="topup", amount_paise=amount_paise)
    try:
        # 1. A retry of a top-up that already succeeded returns the original result, even if
        #    today's limit is now used up (that's why this comes BEFORE the limit check).
        previous = idempotency.find_previous(db, user_id, idempotency_key, req_hash)
        if previous is not None:
            return MoneyResult(previous, replayed=True)

        user_wallet = wallet_for_user(db, user_id)
        system_id = system_wallet_id(db)

        # 2. Lock. Every top-up locks the system wallet, so top-ups run one at a time
        #    (fine for a demo; see the README for how a real system would scale this).
        wallets = _lock_wallets(db, system_id, user_wallet.id)

        # 3. Claim the idempotency key.
        txn_id = _insert_transaction(
            db,
            initiated_by_user_id=user_id,
            sender_wallet_id=system_id,
            receiver_wallet_id=user_wallet.id,
            amount_paise=amount_paise,
            type="topup",
            idempotency_key=idempotency_key,
            request_hash=req_hash,
        )
        if txn_id is None:
            return _replay_after_race(db, user_id, idempotency_key, req_hash)

        # 4. Daily limit. The sum includes the row we just inserted. Holding the wallet lock means
        #    two parallel top-ups by the same user can't both squeeze under the limit.
        limit = get_settings().topup_daily_limit_paise
        used = topped_up_today(db, user_id)
        if used > limit:
            already = used - amount_paise
            db.rollback()
            raise AppError(
                422,
                "DAILY_TOPUP_LIMIT",
                "That would go over today's demo-money limit.",
                details={"limit_paise": limit, "used_today_paise": already, "remaining_paise": max(0, limit - already)},
            )

        # 5 + 6.
        _write_ledger(db, txn_id, wallets[system_id], wallets[user_wallet.id], amount_paise)
        db.commit()
    except BaseException:
        db.rollback()
        raise

    logger.info("topup_completed", extra={"fields": {"user_id": user_id, "txn_id": txn_id, "amount_paise": amount_paise}})
    return MoneyResult(db.get(Transaction, txn_id), replayed=False)


def find_recipient(db: Session, *, sender_user_id: int, to_email: str) -> tuple[User, Wallet]:
    row = db.execute(select(User, Wallet).join(Wallet, Wallet.user_id == User.id).where(User.email == to_email)).first()
    if row is None:
        raise AppError(404, "RECIPIENT_NOT_FOUND", "We couldn't find a PaisaFlow account with that email.")
    user, wallet = row
    if user.id == sender_user_id:
        raise AppError(422, "SELF_TRANSFER", "You can't send money to yourself.")  # Rule 7
    return user, wallet


def transfer(
    db: Session, *, user_id: int, to_email: str, amount_paise: int, note: str | None, idempotency_key: str
) -> MoneyResult:
    """Send money from the user's wallet to another user's wallet."""
    req_hash = idempotency.request_hash(type="transfer", to_email=to_email, amount_paise=amount_paise, note=note)
    try:
        # 1. Replay check first: a retry gets the original answer even if, say, the balance is now too low.
        previous = idempotency.find_previous(db, user_id, idempotency_key, req_hash)
        if previous is not None:
            return MoneyResult(previous, replayed=True)

        sender_wallet = wallet_for_user(db, user_id)
        _, receiver_wallet = find_recipient(db, sender_user_id=user_id, to_email=to_email)

        # 2. Lock both wallets in id order.
        wallets = _lock_wallets(db, sender_wallet.id, receiver_wallet.id)
        sender, receiver = wallets[sender_wallet.id], wallets[receiver_wallet.id]

        # 3. Claim the idempotency key.
        txn_id = _insert_transaction(
            db,
            initiated_by_user_id=user_id,
            sender_wallet_id=sender.id,
            receiver_wallet_id=receiver.id,
            amount_paise=amount_paise,
            type="transfer",
            note=note,
            idempotency_key=idempotency_key,
            request_hash=req_hash,
        )
        if txn_id is None:
            return _replay_after_race(db, user_id, idempotency_key, req_hash)

        # 4. Balance check on the LOCKED row: no other transfer can spend this money meanwhile.
        if sender.balance_paise < amount_paise:
            balance = sender.balance_paise
            db.rollback()
            raise AppError(
                422,
                "INSUFFICIENT_FUNDS",
                "You don't have enough balance for this payment.",
                details={"balance_paise": balance, "amount_paise": amount_paise},
            )

        # 5. Move the money.
        _write_ledger(db, txn_id, sender, receiver, amount_paise)

        # 6. Fraud flags, in the SAME transaction: the transfer and its alerts commit together or not at all.
        fraud_service.check_transfer(
            db, txn_id=txn_id, sender_wallet_id=sender.id, receiver_wallet_id=receiver.id, amount_paise=amount_paise
        )

        # 7. COMMIT.
        db.commit()
    except BaseException:
        # Anything unexpected (a bug, the DB going away, Ctrl-C): undo the whole transfer.
        db.rollback()
        raise

    logger.info("transfer_completed", extra={"fields": {"user_id": user_id, "txn_id": txn_id, "amount_paise": amount_paise}})
    return MoneyResult(db.get(Transaction, txn_id), replayed=False)

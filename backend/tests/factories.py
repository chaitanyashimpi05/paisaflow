"""Small helpers that insert rows directly, for testing database-level rules."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LedgerEntry, Transaction, User, Wallet


def make_user(db: Session, email: str | None = None, name: str = "Test User", balance_paise: int = 0) -> tuple[User, Wallet]:
    user = User(name=name, email=email or f"{uuid.uuid4().hex[:10]}@example.com", password_hash="not-a-real-hash")
    db.add(user)
    db.flush()
    wallet = Wallet(user_id=user.id, balance_paise=balance_paise)
    db.add(wallet)
    db.flush()
    return user, wallet


def system_wallet(db: Session) -> Wallet:
    return db.scalars(select(Wallet).where(Wallet.is_system)).one()


def make_transaction(
    db: Session,
    initiator: User,
    sender: Wallet,
    receiver: Wallet,
    amount_paise: int,
    *,
    type_: str = "transfer",
    idempotency_key: str | None = None,
) -> Transaction:
    txn = Transaction(
        initiated_by_user_id=initiator.id,
        sender_wallet_id=sender.id,
        receiver_wallet_id=receiver.id,
        amount_paise=amount_paise,
        type=type_,
        idempotency_key=idempotency_key or uuid.uuid4().hex,
        request_hash="test-hash",
    )
    db.add(txn)
    db.flush()
    return txn


def add_entries(db: Session, txn: Transaction, *entries: tuple[Wallet, int]) -> None:
    for wallet, amount in entries:
        # These DB-rule tests set balances directly, so the running balance is simply the wallet's balance.
        db.add(
            LedgerEntry(transaction_id=txn.id, wallet_id=wallet.id, amount_paise=amount, balance_after_paise=wallet.balance_paise)
        )
    db.flush()

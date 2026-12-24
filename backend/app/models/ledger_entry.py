from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_column


class LedgerEntry(Base):
    """Double-entry bookkeeping: each transaction has one negative and one positive entry.

    Append-only: a trigger blocks UPDATE and DELETE. Mistakes are fixed with a new transaction, never by editing history.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount_paise <> 0", name="ck_ledger_entries_amount_non_zero"),
        Index("ix_ledger_entries_transaction_id", "transaction_id"),
        Index("ix_ledger_entries_wallet_created", "wallet_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("transactions.id", ondelete="RESTRICT", name="fk_ledger_entries_transaction_id_transactions"),
        nullable=False,
    )
    wallet_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_ledger_entries_wallet_id_wallets"),
        nullable=False,
    )
    # Signed: negative = money out of this wallet, positive = money in.
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The wallet's balance right after this line, like the "Balance" column of a bank passbook.
    # Safe to store because the ledger is append-only: a line, and so its running balance, never changes.
    balance_after_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = created_at_column()

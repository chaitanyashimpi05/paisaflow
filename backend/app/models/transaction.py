import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_column


class Transaction(Base):
    """One money movement. The ledger_entries rows are the proof of where the money went.

    Database triggers (see the first migration) also guarantee:
      - at COMMIT, exactly 2 ledger entries exist: -amount on the sender, +amount on the receiver (Rule 3)
      - rows are never deleted, and only `status` may ever change
    """

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_transactions_amount_positive"),  # Rule 7
        CheckConstraint("sender_wallet_id <> receiver_wallet_id", name="ck_transactions_not_self"),  # Rule 7
        CheckConstraint("type IN ('topup', 'transfer')", name="ck_transactions_type"),
        CheckConstraint("status IN ('completed')", name="ck_transactions_status"),
        CheckConstraint("note IS NULL OR char_length(note) <= 140", name="ck_transactions_note_length"),
        CheckConstraint("char_length(idempotency_key) BETWEEN 1 AND 100", name="ck_transactions_idem_key_length"),
        # Rule 6: an idempotency key can be used once per user.
        UniqueConstraint("initiated_by_user_id", "idempotency_key", name="uq_transactions_user_idem_key"),
        UniqueConstraint("public_id", name="uq_transactions_public_id"),
        # History pages and fraud checks look up "transactions for wallet X, newest first".
        Index("ix_transactions_sender_created", "sender_wallet_id", "created_at", "id"),
        Index("ix_transactions_receiver_created", "receiver_wallet_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # Exposed in URLs and the UI instead of the sequential id, so outsiders can't guess or count transactions.
    public_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, server_default=text("gen_random_uuid()"))
    initiated_by_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT", name="fk_transactions_initiated_by_user_id_users"),
        nullable=False,
    )
    sender_wallet_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_transactions_sender_wallet_id_wallets"),
        nullable=False,
    )
    receiver_wallet_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_transactions_receiver_wallet_id_wallets"),
        nullable=False,
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="completed")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    # SHA-256 of the request details, so a reused key with *different* details can be told apart (409).
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_column()

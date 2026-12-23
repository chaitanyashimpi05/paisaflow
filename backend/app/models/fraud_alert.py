from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_column


class FraudAlert(Base):
    """A transfer flagged for human review. Flagging never blocks the transfer."""

    __tablename__ = "fraud_alerts"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('velocity', 'large_amount', 'large_new_receiver')", name="ck_fraud_alerts_reason"
        ),
        CheckConstraint("status IN ('open', 'reviewed')", name="ck_fraud_alerts_status"),
        # 'reviewed' must say who and when; 'open' must have neither.
        CheckConstraint(
            "(status = 'open' AND reviewed_by IS NULL AND reviewed_at IS NULL)"
            " OR (status = 'reviewed' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="ck_fraud_alerts_review_fields",
        ),
        # The same rule can't flag the same transaction twice.
        UniqueConstraint("transaction_id", "reason", name="uq_fraud_alerts_transaction_reason"),
        Index("ix_fraud_alerts_status_created", "status", "created_at"),
        Index("ix_fraud_alerts_reviewed_by", "reviewed_by"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("transactions.id", ondelete="RESTRICT", name="fk_fraud_alerts_transaction_id_transactions"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT", name="fk_fraud_alerts_reviewed_by_users"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = created_at_column()

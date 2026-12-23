from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_column


class Wallet(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        # Rule 4: user wallets can never go below zero. Only the system wallet may.
        CheckConstraint("is_system OR balance_paise >= 0", name="ck_wallets_balance_non_negative"),
        # A wallet belongs to exactly one user, unless it is the system wallet (which has no user).
        CheckConstraint(
            "(is_system AND user_id IS NULL) OR (NOT is_system AND user_id IS NOT NULL)",
            name="ck_wallets_owner",
        ),
        # One wallet per user.
        UniqueConstraint("user_id", name="uq_wallets_user_id"),
        # At most one system wallet: a unique index over only the rows where is_system is true.
        Index("uq_wallets_single_system", "is_system", unique=True, postgresql_where=text("is_system")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT", name="fk_wallets_user_id_users"), nullable=True
    )
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Rule 1: money is integer paise. ₹1,250.50 is stored as 125050.
    balance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = created_at_column()

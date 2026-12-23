from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, PrimaryKeyConstraint, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RateLimitBucket(Base):
    """Fixed-window counter, e.g. key='login:1.2.3.4:asha@x.com', window_start=12:05:00, count=3."""

    __tablename__ = "rate_limit_buckets"
    __table_args__ = (
        PrimaryKeyConstraint("key", "window_start", name="pk_rate_limit_buckets"),
        CheckConstraint("count >= 0", name="ck_rate_limit_buckets_count_non_negative"),
        # For deleting old windows.
        Index("ix_rate_limit_buckets_window_start", "window_start"),
    )

    key: Mapped[str] = mapped_column(Text, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)

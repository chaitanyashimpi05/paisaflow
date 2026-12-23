from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def created_at_column() -> Mapped[datetime]:
    """timestamptz, set by the database (UTC), never by the app."""
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

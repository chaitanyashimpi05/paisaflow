"""Add sessions.last_seen_at for the idle timeout.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-24

Safety: ADD COLUMN ... NOT NULL with a constant-like default (now() is evaluated once) is a
metadata-only change on Postgres 11+, so it doesn't rewrite the table. Existing sessions get
"seen now", which is harmless. Old app code ignores the new column, so it is backward compatible.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("sessions", "last_seen_at")

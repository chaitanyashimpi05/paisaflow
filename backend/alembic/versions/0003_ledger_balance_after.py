"""Add ledger_entries.balance_after_paise (the passbook running balance).

Revision ID: 0003
Revises: 0002

Three steps, so the NOT NULL constraint is only added once every row has a value:
  1. add the column as nullable
  2. backfill it from a running sum per wallet
  3. set NOT NULL

The backfill must UPDATE an append-only table, so the append-only trigger is switched off for this
one statement and switched straight back on, inside the same migration transaction. Nothing else
can write in between, because the whole migration is one transaction.

At this project's size one UPDATE is fine. On a large production ledger the backfill would run in
batches from a separate script, with the NOT NULL added afterwards (see the migration-safety notes).
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE ledger_entries ADD COLUMN balance_after_paise bigint")
    op.execute("ALTER TABLE ledger_entries DISABLE TRIGGER ledger_entries_append_only")
    op.execute(
        """
        UPDATE ledger_entries le
           SET balance_after_paise = running.total
          FROM (
                SELECT le2.id,
                       SUM(le2.amount_paise) OVER (
                           PARTITION BY le2.wallet_id ORDER BY t.created_at, t.id
                       ) AS total
                  FROM ledger_entries le2
                  JOIN transactions t ON t.id = le2.transaction_id
               ) AS running
         WHERE running.id = le.id
        """
    )
    op.execute("ALTER TABLE ledger_entries ENABLE TRIGGER ledger_entries_append_only")
    op.execute("ALTER TABLE ledger_entries ALTER COLUMN balance_after_paise SET NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE ledger_entries DROP COLUMN balance_after_paise")

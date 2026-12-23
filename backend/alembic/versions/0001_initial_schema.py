"""Initial schema: users, wallets, transactions, ledger, fraud alerts, sessions, rate limits.

Also installs the database triggers that enforce the money rules, and creates the single system wallet.

Revision ID: 0001
Revises:
Create Date: 2026-12-23

Safety notes:
- Every table is new and empty, so plain CREATE INDEX (not CONCURRENTLY) and immediate CHECKs are fine here.
  Later migrations on populated tables must use CONCURRENTLY / NOT VALID (see migration-safety rules).
- The system wallet INSERT is reference data the app can't run without, not a backfill.
- downgrade() removes everything this revision created, including all data. Only use it on dev/test databases.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import CITEXT

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _created_at() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


# ---------------------------------------------------------------------------
# Rule 3: every transaction's ledger entries must be exactly
#   (sender_wallet, -amount) and (receiver_wallet, +amount).
# That implies they sum to zero. Checked at COMMIT time (deferred), because
# the transaction row and its entries are inserted one after another.
# ---------------------------------------------------------------------------
LEDGER_FUNCTIONS = """
CREATE FUNCTION assert_transaction_ledger(p_transaction_id bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v_sender      bigint;
    v_receiver    bigint;
    v_amount      bigint;
    v_entry_count integer;
    v_sender_ok   integer;
    v_receiver_ok integer;
BEGIN
    SELECT sender_wallet_id, receiver_wallet_id, amount_paise
      INTO v_sender, v_receiver, v_amount
      FROM transactions
     WHERE id = p_transaction_id;

    SELECT count(*),
           count(*) FILTER (WHERE wallet_id = v_sender   AND amount_paise = -v_amount),
           count(*) FILTER (WHERE wallet_id = v_receiver AND amount_paise =  v_amount)
      INTO v_entry_count, v_sender_ok, v_receiver_ok
      FROM ledger_entries
     WHERE transaction_id = p_transaction_id;

    IF v_entry_count <> 2 OR v_sender_ok <> 1 OR v_receiver_ok <> 1 THEN
        RAISE EXCEPTION
            'ledger for transaction % is invalid: % entries (sender match %, receiver match %)',
            p_transaction_id, v_entry_count, v_sender_ok, v_receiver_ok
            USING ERRCODE = 'check_violation', CONSTRAINT = 'ledger_matches_transaction';
    END IF;
END;
$$;

-- Fires once per inserted transaction: catches a transaction committed with ZERO entries.
CREATE FUNCTION trg_transactions_check_ledger() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM assert_transaction_ledger(NEW.id);
    RETURN NULL;
END;
$$;

-- Fires once per inserted entry: catches entries added to an existing transaction later.
CREATE FUNCTION trg_ledger_entries_check_ledger() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM assert_transaction_ledger(NEW.transaction_id);
    RETURN NULL;
END;
$$;

-- Ledger history is append-only.
CREATE FUNCTION trg_ledger_entries_forbid_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger_entries is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$;

-- Transactions can't be deleted, and only `status` may change (so a future 'reversed' state stays possible).
CREATE FUNCTION trg_transactions_guard_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'transactions cannot be deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (NEW.id, NEW.public_id, NEW.initiated_by_user_id, NEW.sender_wallet_id, NEW.receiver_wallet_id,
        NEW.amount_paise, NEW.type, NEW.note, NEW.idempotency_key, NEW.request_hash, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.public_id, OLD.initiated_by_user_id, OLD.sender_wallet_id, OLD.receiver_wallet_id,
        OLD.amount_paise, OLD.type, OLD.note, OLD.idempotency_key, OLD.request_hash, OLD.created_at)
    THEN
        RAISE EXCEPTION 'only transactions.status may be updated' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

LEDGER_TRIGGERS = """
CREATE CONSTRAINT TRIGGER transactions_ledger_check
    AFTER INSERT ON transactions
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION trg_transactions_check_ledger();

CREATE CONSTRAINT TRIGGER ledger_entries_ledger_check
    AFTER INSERT ON ledger_entries
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION trg_ledger_entries_check_ledger();

CREATE TRIGGER ledger_entries_append_only
    BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION trg_ledger_entries_forbid_change();

CREATE TRIGGER transactions_immutable
    BEFORE UPDATE OR DELETE ON transactions
    FOR EACH ROW EXECUTE FUNCTION trg_transactions_guard_change();
"""

FUNCTION_NAMES = [
    "trg_transactions_guard_change()",
    "trg_ledger_entries_forbid_change()",
    "trg_ledger_entries_check_ledger()",
    "trg_transactions_check_ledger()",
    "assert_transaction_ledger(bigint)",
]


def upgrade() -> None:
    # citext = case-insensitive text, for emails. It is a "trusted" extension, so a database owner can install it.
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", CITEXT(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), server_default="user", nullable=False),
        _created_at(),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 100", name="ck_users_name_length"),
        sa.CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "wallets",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT", name="fk_wallets_user_id_users"),
            nullable=True,
        ),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("balance_paise", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        _created_at(),
        sa.CheckConstraint("is_system OR balance_paise >= 0", name="ck_wallets_balance_non_negative"),
        sa.CheckConstraint(
            "(is_system AND user_id IS NULL) OR (NOT is_system AND user_id IS NOT NULL)", name="ck_wallets_owner"
        ),
        sa.UniqueConstraint("user_id", name="uq_wallets_user_id"),
    )
    op.create_index(
        "uq_wallets_single_system", "wallets", ["is_system"], unique=True, postgresql_where=sa.text("is_system")
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("public_id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "initiated_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT", name="fk_transactions_initiated_by_user_id_users"),
            nullable=False,
        ),
        sa.Column(
            "sender_wallet_id",
            sa.BigInteger(),
            sa.ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_transactions_sender_wallet_id_wallets"),
            nullable=False,
        ),
        sa.Column(
            "receiver_wallet_id",
            sa.BigInteger(),
            sa.ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_transactions_receiver_wallet_id_wallets"),
            nullable=False,
        ),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="completed", nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        _created_at(),
        sa.CheckConstraint("amount_paise > 0", name="ck_transactions_amount_positive"),
        sa.CheckConstraint("sender_wallet_id <> receiver_wallet_id", name="ck_transactions_not_self"),
        sa.CheckConstraint("type IN ('topup', 'transfer')", name="ck_transactions_type"),
        sa.CheckConstraint("status IN ('completed')", name="ck_transactions_status"),
        sa.CheckConstraint("note IS NULL OR char_length(note) <= 140", name="ck_transactions_note_length"),
        sa.CheckConstraint(
            "char_length(idempotency_key) BETWEEN 1 AND 100", name="ck_transactions_idem_key_length"
        ),
        sa.UniqueConstraint("initiated_by_user_id", "idempotency_key", name="uq_transactions_user_idem_key"),
        sa.UniqueConstraint("public_id", name="uq_transactions_public_id"),
    )
    op.create_index(
        "ix_transactions_sender_created", "transactions", ["sender_wallet_id", "created_at", "id"]
    )
    op.create_index(
        "ix_transactions_receiver_created", "transactions", ["receiver_wallet_id", "created_at", "id"]
    )

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "transactions.id", ondelete="RESTRICT", name="fk_ledger_entries_transaction_id_transactions"
            ),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.BigInteger(),
            sa.ForeignKey("wallets.id", ondelete="RESTRICT", name="fk_ledger_entries_wallet_id_wallets"),
            nullable=False,
        ),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        _created_at(),
        sa.CheckConstraint("amount_paise <> 0", name="ck_ledger_entries_amount_non_zero"),
    )
    op.create_index("ix_ledger_entries_transaction_id", "ledger_entries", ["transaction_id"])
    op.create_index("ix_ledger_entries_wallet_created", "ledger_entries", ["wallet_id", "created_at"])

    op.create_table(
        "fraud_alerts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.BigInteger(),
            sa.ForeignKey("transactions.id", ondelete="RESTRICT", name="fk_fraud_alerts_transaction_id_transactions"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column(
            "reviewed_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT", name="fk_fraud_alerts_reviewed_by_users"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "reason IN ('velocity', 'large_amount', 'large_new_receiver')", name="ck_fraud_alerts_reason"
        ),
        sa.CheckConstraint("status IN ('open', 'reviewed')", name="ck_fraud_alerts_status"),
        sa.CheckConstraint(
            "(status = 'open' AND reviewed_by IS NULL AND reviewed_at IS NULL)"
            " OR (status = 'reviewed' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="ck_fraud_alerts_review_fields",
        ),
        sa.UniqueConstraint("transaction_id", "reason", name="uq_fraud_alerts_transaction_reason"),
    )
    op.create_index("ix_fraud_alerts_status_created", "fraud_alerts", ["status", "created_at"])
    op.create_index("ix_fraud_alerts_reviewed_by", "fraud_alerts", ["reviewed_by"])

    op.create_table(
        "sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_sessions_user_id_users"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        _created_at(),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
        sa.CheckConstraint("expires_at > created_at", name="ck_sessions_expiry_after_creation"),
        sa.CheckConstraint(
            "user_agent IS NULL OR char_length(user_agent) <= 500", name="ck_sessions_user_agent_length"
        ),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])

    op.create_table(
        "rate_limit_buckets",
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("key", "window_start", name="pk_rate_limit_buckets"),
        sa.CheckConstraint("count >= 0", name="ck_rate_limit_buckets_count_non_negative"),
    )
    op.create_index("ix_rate_limit_buckets_window_start", "rate_limit_buckets", ["window_start"])

    op.execute(LEDGER_FUNCTIONS)
    op.execute(LEDGER_TRIGGERS)

    # The one system wallet. It funds demo top-ups, so its balance goes negative as users add demo money.
    op.execute("INSERT INTO wallets (is_system, balance_paise) VALUES (true, 0)")


def downgrade() -> None:
    # Dropping a table also drops its triggers.
    for table in ["rate_limit_buckets", "sessions", "fraud_alerts", "ledger_entries", "transactions", "wallets", "users"]:
        op.drop_table(table)
    for fn in FUNCTION_NAMES:
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    op.execute("DROP EXTENSION IF EXISTS citext")

"""Migrations: they must apply, roll back cleanly, and match the SQLAlchemy models."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from app.core.db import get_engine
from app.models import Base
from tests.conftest import alembic_config

APP_TABLES = {"users", "wallets", "transactions", "ledger_entries", "fraud_alerts", "sessions", "rate_limit_buckets"}


def _tables() -> set[str]:
    engine = get_engine()
    engine.dispose()  # make sure we see the latest schema
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_downgrade_then_upgrade_round_trip() -> None:
    cfg = alembic_config()
    try:
        command.downgrade(cfg, "base")
        assert _tables() == set()
        with get_engine().connect() as conn:
            leftover_functions = conn.scalar(
                text("SELECT count(*) FROM pg_proc WHERE proname = 'assert_transaction_ledger'")
            )
        assert leftover_functions == 0
    finally:
        # Always end at head, so the other tests still have a schema.
        command.upgrade(cfg, "head")

    assert _tables() == APP_TABLES
    with get_engine().connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM wallets WHERE is_system")) == 1


def test_0003_backfills_running_balances_for_existing_history(make_user) -> None:
    """Real history first, then drop the column (downgrade) and rebuild it (upgrade): the backfill must
    produce exactly the running balances the app would have written, and leave the ledger append-only."""
    from sqlalchemy.orm import Session

    from tests.helpers import assert_books_balance, send, topup

    asha, ravi = make_user("asha@example.com"), make_user("ravi@example.com")
    topup(asha, 1_000_00)
    topup(ravi, 300_00)
    send(asha, "ravi@example.com", 250_00)
    send(ravi, "asha@example.com", 40_00)
    get_engine().dispose()  # the app's pooled connections must not hold locks across the migration

    cfg = alembic_config()
    try:
        command.downgrade(cfg, "0002")
        command.upgrade(cfg, "head")
    finally:
        command.upgrade(cfg, "head")
        get_engine().dispose()

    with Session(get_engine()) as db:
        assert_books_balance(db)
        assert db.scalars(text("SELECT balance_after_paise FROM ledger_entries ORDER BY id")).all() == [
            -1_000_00, 1_000_00,  # top-up to Asha: system wallet, Asha
            -1_300_00, 300_00,  # top-up to Ravi
            750_00, 550_00,  # Asha -> Ravi 250
            510_00, 790_00,  # Ravi -> Asha 40
        ]
        # The trigger was switched back on: history still can't be edited.
        with pytest.raises(Exception, match="append-only"):
            db.execute(text("UPDATE ledger_entries SET balance_after_paise = 0"))


def test_models_match_migrations() -> None:
    """If someone edits a model and forgets a migration (or the reverse), this fails.

    Note: Alembic doesn't compare CHECK constraints or triggers. The constraint tests cover those.
    """
    with get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []

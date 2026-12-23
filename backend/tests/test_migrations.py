"""Migrations: they must apply, roll back cleanly, and match the SQLAlchemy models."""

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


def test_models_match_migrations() -> None:
    """If someone edits a model and forgets a migration (or the reverse), this fails.

    Note: Alembic doesn't compare CHECK constraints or triggers. The constraint tests cover those.
    """
    with get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []

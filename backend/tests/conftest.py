"""Test setup: a real PostgreSQL test database, migrated with Alembic, wiped before every test.

Safety: refuses to run unless the database name ends in "_test", so it can never wipe your dev data.
"""

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

BACKEND_DIR = Path(__file__).resolve().parent.parent


class _TestEnv(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")
    test_database_url: str


def _resolve_test_url() -> str:
    url = _TestEnv().test_database_url
    db_name = make_url(url).database or ""
    if not re.fullmatch(r"[a-z0-9_]+_test", db_name):
        raise RuntimeError(f"TEST_DATABASE_URL must point at a database whose name ends in _test (got {db_name!r}).")
    return url


TEST_DATABASE_URL = _resolve_test_url()

# Point the app at the test database BEFORE any app module creates an engine.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["APP_ENV"] = "test"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_engine, get_sessionmaker  # noqa: E402

get_settings.cache_clear()


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["configure_logger"] = False  # keep pytest's logging setup intact
    return cfg


def _create_database_if_missing(url: str) -> None:
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": target.database})
        if not exists:
            # Name already validated against [a-z0-9_]+ above, so quoting it here is safe.
            conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    _create_database_if_missing(TEST_DATABASE_URL)
    command.upgrade(alembic_config(), "head")
    yield
    get_engine().dispose()


# TRUNCATE skips the append-only row triggers. That is fine for tests (see the deployment guide for production).
_RESET_SQL = """
TRUNCATE ledger_entries, fraud_alerts, transactions, sessions, rate_limit_buckets RESTART IDENTITY;
DELETE FROM wallets WHERE NOT is_system;
UPDATE wallets SET balance_paise = 0 WHERE is_system;
DELETE FROM users;
"""


@pytest.fixture(autouse=True)
def clean_database(migrated_database: None) -> None:
    with get_engine().begin() as conn:
        # The migration round-trip test may leave the DB at base if it fails halfway; skip the reset then.
        has_tables = conn.scalar(text("SELECT to_regclass('public.wallets') IS NOT NULL"))
        if has_tables:
            conn.execute(text(_RESET_SQL))


@pytest.fixture
def db() -> Iterator:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def make_user():
    """Factory: make_user("asha@example.com") -> a TestClient already signed up and logged in as Asha."""
    from fastapi.testclient import TestClient

    from app.main import app
    from tests.helpers import signup

    opened: list = []

    def _make(email: str, name: str = "Test User"):
        c = TestClient(app, base_url="https://testserver")
        c.__enter__()
        opened.append(c)
        assert signup(c, email, name=name).status_code == 201
        return c

    yield _make
    for c in opened:
        c.__exit__(None, None, None)


@pytest.fixture
def client() -> Iterator:
    from fastapi.testclient import TestClient

    from app.main import app

    # https:// so the client sends our Secure cookies back, the same as a real browser would.
    with TestClient(app, base_url="https://testserver") as c:
        yield c

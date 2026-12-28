"""The demo seed: it must leave books that balance, exercise every fraud rule, and refuse when unsafe."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app import demo_seed
from app.demo_seed import SeedError, seed_demo
from app.models import FraudAlert, Transaction, User
from tests.helpers import assert_books_balance, login


def test_seed_creates_a_month_that_balances(db, client):
    result = seed_demo(db, password="seed-pass-123")

    assert_books_balance(db)  # totals, ledger sum, per-wallet sums and every stored running balance
    assert [a.email for a in result.accounts] == [
        "asha@example.com",
        "ravi@example.com",
        "meera@example.com",
        "kabir@example.com",
        "priya@example.com",
    ]
    assert all(a.balance_paise >= 0 for a in result.accounts)
    assert result.transactions == db.scalar(select(func.count()).select_from(Transaction)) > 30

    # History really is spread over the past month, not stamped "now".
    days = db.scalar(select(func.count(func.distinct(func.date(Transaction.created_at)))))
    assert days >= 20

    # Every fraud rule fired, and the admin page has both open and reviewed alerts.
    reasons = set(db.scalars(select(FraudAlert.reason)).all())
    assert reasons == {"velocity", "large_amount", "large_new_receiver"}
    assert db.scalar(select(func.count()).where(FraudAlert.status == "reviewed")) == 1
    assert result.open_alerts == db.scalar(select(func.count()).where(FraudAlert.status == "open")) >= 1

    # The printed password works, and only Priya is an admin.
    assert login(client, "asha@example.com", "seed-pass-123").status_code == 200
    assert db.scalars(select(User.email).where(User.role == "admin")).all() == ["priya@example.com"]


def test_seed_refuses_a_second_run(db):
    seed_demo(db, password="seed-pass-123")
    with pytest.raises(SeedError, match="already exist"):
        seed_demo(db, password="seed-pass-123")


def test_seed_refuses_a_database_with_transactions(db, make_user):
    from tests.helpers import topup

    assert topup(make_user("someone@example.org"), 100_00).status_code == 201
    with pytest.raises(SeedError, match="already has transactions"):
        seed_demo(db, password="seed-pass-123")
    assert db.scalar(select(func.count()).select_from(User).where(User.email == "asha@example.com")) == 0


def test_seed_refuses_production(db, monkeypatch):
    monkeypatch.setattr(demo_seed, "get_settings", lambda: SimpleNamespace(app_env="production"))
    with pytest.raises(SeedError, match="production"):
        seed_demo(db, password="seed-pass-123")
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_seed_rejects_a_short_password(db):
    with pytest.raises(SeedError, match="8 to 128"):
        seed_demo(db, password="short")

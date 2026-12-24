"""Wallet balance, demo top-ups and the daily limit."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from tests.helpers import assert_books_balance, balance, csrf_headers, new_key, topup

LIMIT = get_settings().topup_daily_limit_paise  # ₹50,000


def test_new_wallet_is_empty_and_labelled_demo(make_user) -> None:
    asha = make_user("asha@example.com")
    wallet = asha.get("/api/wallet").json()
    assert wallet["balance_paise"] == 0
    assert wallet["is_demo_money"] is True
    assert wallet["topped_up_today_paise"] == 0


def test_wallet_requires_login(client) -> None:
    assert client.get("/api/wallet").status_code == 401


def test_topup_moves_money_from_the_system_wallet(make_user, db: Session) -> None:
    asha = make_user("asha@example.com")
    res = topup(asha, 1_250_50)  # ₹1,250.50
    assert res.status_code == 201
    body = res.json()
    assert body["type"] == "topup" and body["direction"] == "in" and body["amount_paise"] == 1_250_50
    assert body["counterparty"] == {"name": "PaisaFlow demo money", "email": None}

    assert balance(asha) == 1_250_50
    assert db.scalar(text("SELECT balance_paise FROM wallets WHERE is_system")) == -1_250_50
    assert db.scalar(text("SELECT count(*) FROM ledger_entries")) == 2
    assert_books_balance(db)


def test_daily_topup_limit(make_user, db: Session) -> None:
    asha = make_user("asha@example.com")
    assert topup(asha, LIMIT - 100).status_code == 201
    assert topup(asha, 100).status_code == 201  # exactly at the limit is fine

    res = topup(asha, 1)
    assert res.status_code == 422
    error = res.json()["error"]
    assert error["code"] == "DAILY_TOPUP_LIMIT"
    assert error["details"]["remaining_paise"] == 0
    assert balance(asha) == LIMIT
    assert db.scalar(text("SELECT count(*) FROM transactions")) == 2  # the refused one left no trace
    assert_books_balance(db)


def test_daily_limit_is_per_user(make_user) -> None:
    asha, ravi = make_user("asha@example.com"), make_user("ravi@example.com")
    assert topup(asha, LIMIT).status_code == 201
    assert topup(ravi, LIMIT).status_code == 201


def test_wallet_shows_how_much_was_topped_up_today(make_user) -> None:
    asha = make_user("asha@example.com")
    topup(asha, 300_00)
    topup(asha, 200_00)
    assert asha.get("/api/wallet").json()["topped_up_today_paise"] == 500_00


@pytest.mark.parametrize("bad_amount", [0, -100, 1.5, 5.0, "5", True, None, LIMIT + 1])
def test_topup_rejects_bad_amounts(make_user, bad_amount) -> None:
    """Strict integers only. 1.5 and 5.0 and "5" would be silently converted by a lenient parser."""
    asha = make_user("asha@example.com")
    res = topup(asha, bad_amount)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"
    assert balance(asha) == 0


@pytest.mark.parametrize("bad_key", [None, "short", "has spaces in it", "x" * 101])
def test_topup_needs_a_valid_idempotency_key(make_user, bad_key) -> None:
    asha = make_user("asha@example.com")
    headers = csrf_headers(asha)
    if bad_key is not None:
        headers["Idempotency-Key"] = bad_key
    res = asha.post("/api/wallet/topup", json={"amount_paise": 100}, headers=headers)
    assert res.status_code == 422
    assert balance(asha) == 0


# ---- idempotency (basic; phase 4 adds races) ----


def test_same_topup_sent_twice_adds_money_once(make_user, db: Session) -> None:
    asha = make_user("asha@example.com")
    key = new_key()
    first = topup(asha, 500_00, key=key)
    retry = topup(asha, 500_00, key=key)

    assert first.status_code == 201
    assert retry.status_code == 200 and retry.headers["Idempotent-Replayed"] == "true"
    assert retry.json() == first.json()  # the original result, byte for byte
    assert balance(asha) == 500_00
    assert_books_balance(db)


def test_same_key_with_a_different_amount_is_a_conflict(make_user) -> None:
    asha = make_user("asha@example.com")
    key = new_key()
    topup(asha, 500_00, key=key)
    res = topup(asha, 900_00, key=key)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert balance(asha) == 500_00


def test_retry_after_the_limit_is_used_up_returns_the_original(make_user) -> None:
    """The replay check runs BEFORE the daily-limit check, so a retry of a successful top-up isn't refused."""
    asha = make_user("asha@example.com")
    key = new_key()
    assert topup(asha, LIMIT, key=key).status_code == 201
    retry = topup(asha, LIMIT, key=key)
    assert retry.status_code == 200
    assert balance(asha) == LIMIT


# ---- chart data ----


def test_summary_has_one_entry_per_day_ending_today(make_user) -> None:
    asha = make_user("asha@example.com")
    topup(asha, 700_00)
    days = asha.get("/api/wallet/summary?days=7").json()["days"]
    assert len(days) == 7
    assert [d["date"] for d in days] == sorted(d["date"] for d in days)
    assert days[-1]["money_in_paise"] == 700_00 and days[-1]["money_out_paise"] == 0
    assert all(d["money_in_paise"] == 0 for d in days[:-1])


@pytest.mark.parametrize("days", [0, 6, 91])
def test_summary_range_is_bounded(make_user, days) -> None:
    asha = make_user("asha@example.com")
    assert asha.get(f"/api/wallet/summary?days={days}").status_code == 422

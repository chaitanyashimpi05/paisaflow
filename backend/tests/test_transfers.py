"""Sending money: the happy path, every refusal, idempotency, and rollback on failure."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.main import app
from app.models import User
from app.services import wallet_service
from tests.helpers import assert_books_balance, balance, csrf_headers, new_key, send, topup


@pytest.fixture
def asha_and_ravi(make_user):
    asha = make_user("asha@example.com", name="Asha Rao")
    ravi = make_user("ravi@example.com", name="Ravi Kumar")
    assert topup(asha, 1_000_00).status_code == 201  # Asha starts with ₹1,000
    return asha, ravi


def test_transfer_moves_money_and_writes_the_ledger(asha_and_ravi, db: Session) -> None:
    asha, ravi = asha_and_ravi
    res = send(asha, "ravi@example.com", 250_00, note="Dinner")
    assert res.status_code == 201
    body = res.json()
    assert body["type"] == "transfer" and body["direction"] == "out" and body["amount_paise"] == 250_00
    assert body["counterparty"] == {"name": "Ravi Kumar", "email": "ravi@example.com"}
    assert body["note"] == "Dinner"

    assert balance(asha) == 750_00
    assert balance(ravi) == 250_00
    ledger = db.execute(
        text("SELECT le.amount_paise FROM ledger_entries le JOIN transactions t ON t.id = le.transaction_id WHERE t.type = 'transfer' ORDER BY le.amount_paise")
    ).scalars().all()
    assert ledger == [-250_00, 250_00]
    assert_books_balance(db)


def test_receiver_sees_it_as_incoming(asha_and_ravi) -> None:
    asha, ravi = asha_and_ravi
    txn_id = send(asha, "ravi@example.com", 100_00).json()["id"]
    seen_by_ravi = ravi.get(f"/api/transactions/{txn_id}").json()
    assert seen_by_ravi["direction"] == "in"
    assert seen_by_ravi["counterparty"]["name"] == "Asha Rao"


def test_recipient_email_is_case_insensitive(asha_and_ravi) -> None:
    asha, ravi = asha_and_ravi
    assert send(asha, "RAVI@Example.com", 1_00).status_code == 201
    assert balance(ravi) == 1_00


def test_can_send_the_whole_balance(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    assert send(asha, "ravi@example.com", 1_000_00).status_code == 201
    assert balance(asha) == 0
    assert_books_balance(db)


def test_insufficient_funds_moves_nothing(asha_and_ravi, db: Session) -> None:
    asha, ravi = asha_and_ravi
    res = send(asha, "ravi@example.com", 1_000_01)  # one paisa too much
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert balance(asha) == 1_000_00 and balance(ravi) == 0
    assert db.scalar(text("SELECT count(*) FROM transactions WHERE type = 'transfer'")) == 0
    assert_books_balance(db)


def test_cannot_send_to_yourself(asha_and_ravi) -> None:
    asha, _ = asha_and_ravi
    res = send(asha, "asha@example.com", 1_00)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "SELF_TRANSFER"
    assert balance(asha) == 1_000_00


def test_unknown_recipient(asha_and_ravi) -> None:
    asha, _ = asha_and_ravi
    res = send(asha, "nobody@example.com", 1_00)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "RECIPIENT_NOT_FOUND"


@pytest.mark.parametrize("bad_amount", [0, -1, 1.5, 5.0, "5", True, None])
def test_transfer_rejects_bad_amounts(asha_and_ravi, bad_amount) -> None:
    asha, ravi = asha_and_ravi
    res = send(asha, "ravi@example.com", bad_amount)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"
    assert balance(asha) == 1_000_00 and balance(ravi) == 0


@pytest.mark.parametrize("bad_note", ["x" * 141, "   ", "line\nbreak"])
def test_transfer_rejects_bad_notes(asha_and_ravi, bad_note) -> None:
    asha, _ = asha_and_ravi
    assert send(asha, "ravi@example.com", 1_00, note=bad_note).status_code == 422


def test_cannot_choose_the_sender(asha_and_ravi) -> None:
    """Mass assignment: the sender always comes from the session, never from the request body."""
    asha, ravi = asha_and_ravi
    res = ravi.post(
        "/api/transfers",
        json={"to_email": "ravi@example.com", "amount_paise": 100_00, "from_wallet_id": 2},
        headers={**csrf_headers(ravi), "Idempotency-Key": new_key()},
    )
    assert res.status_code == 422
    assert balance(asha) == 1_000_00


def test_transfer_requires_login_and_csrf(asha_and_ravi) -> None:
    asha, _ = asha_and_ravi
    body = {"to_email": "ravi@example.com", "amount_paise": 1_00}
    assert asha.post("/api/transfers", json=body, headers={"Idempotency-Key": new_key()}).status_code == 403
    with TestClient(app, base_url="https://testserver") as stranger:
        res = stranger.post("/api/transfers", json=body, headers={**csrf_headers(stranger), "Idempotency-Key": new_key()})
        assert res.status_code == 401


# ---- idempotency (basic) ----


def test_double_click_sends_money_once(asha_and_ravi, db: Session) -> None:
    asha, ravi = asha_and_ravi
    key = new_key()
    first = send(asha, "ravi@example.com", 300_00, note="Rent", key=key)
    second = send(asha, "ravi@example.com", 300_00, note="Rent", key=key)
    assert first.status_code == 201 and second.status_code == 200
    assert second.json() == first.json()
    assert balance(asha) == 700_00 and balance(ravi) == 300_00
    assert_books_balance(db)


@pytest.mark.parametrize(
    "changed", [{"amount_paise": 301_00}, {"note": "Other"}, {"to_email": "asha2@example.com"}]
)
def test_reused_key_with_different_details_is_refused(asha_and_ravi, make_user, changed) -> None:
    asha, ravi = asha_and_ravi
    make_user("asha2@example.com")
    key = new_key()
    send(asha, "ravi@example.com", 300_00, note="Rent", key=key)
    body = {"to_email": "ravi@example.com", "amount_paise": 300_00, "note": "Rent", **changed}
    res = asha.post("/api/transfers", json=body, headers={**csrf_headers(asha), "Idempotency-Key": key})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert balance(asha) == 700_00


def test_a_topup_key_cannot_be_reused_for_a_transfer(asha_and_ravi) -> None:
    asha, _ = asha_and_ravi
    key = new_key()
    topup(asha, 10_00, key=key)
    assert send(asha, "ravi@example.com", 10_00, key=key).status_code == 409


def test_different_users_can_use_the_same_key(asha_and_ravi) -> None:
    asha, ravi = asha_and_ravi
    topup(ravi, 50_00)
    key = new_key()
    assert send(asha, "ravi@example.com", 10_00, key=key).status_code == 201
    assert send(ravi, "asha@example.com", 10_00, key=key).status_code == 201


# ---- all or nothing (Rule 2) ----


def test_crash_halfway_through_a_transfer_rolls_everything_back(asha_and_ravi, db: Session, monkeypatch) -> None:
    """Simulate a crash AFTER the balances changed and the ledger lines were added, but before COMMIT."""
    asha, ravi = asha_and_ravi
    real_write_ledger = wallet_service._write_ledger

    def write_then_crash(*args, **kwargs):
        real_write_ledger(*args, **kwargs)
        raise RuntimeError("simulated power cut")

    monkeypatch.setattr(wallet_service, "_write_ledger", write_then_crash)
    asha_id = db.scalar(select(User.id).where(User.email == "asha@example.com"))
    with get_sessionmaker()() as session, pytest.raises(RuntimeError, match="power cut"):
        wallet_service.transfer(
            session, user_id=asha_id, to_email="ravi@example.com", amount_paise=400_00, note=None, idempotency_key=new_key()
        )

    assert balance(asha) == 1_000_00 and balance(ravi) == 0
    assert db.scalar(text("SELECT count(*) FROM transactions WHERE type = 'transfer'")) == 0
    assert db.scalar(text("SELECT count(*) FROM ledger_entries")) == 2  # only the original top-up
    assert_books_balance(db)


def test_crash_returns_a_generic_500_to_the_client(asha_and_ravi, monkeypatch) -> None:
    asha, ravi = asha_and_ravi

    def crash(*args, **kwargs):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(wallet_service, "_write_ledger", crash)
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False, cookies=asha.cookies) as c:
        res = send(c, "ravi@example.com", 1_00)
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in res.text
    assert balance(asha) == 1_000_00


# ---- review step ----


def test_preview_shows_a_short_name_and_moves_nothing(asha_and_ravi) -> None:
    asha, ravi = asha_and_ravi
    res = asha.post("/api/transfers/preview", json={"to_email": "ravi@example.com"}, headers=csrf_headers(asha))
    assert res.status_code == 200
    assert res.json() == {"display_name": "Ravi K.", "email": "ravi@example.com"}
    assert balance(asha) == 1_000_00 and balance(ravi) == 0


@pytest.mark.parametrize(("email", "code"), [("nobody@example.com", "RECIPIENT_NOT_FOUND"), ("asha@example.com", "SELF_TRANSFER")])
def test_preview_refusals(asha_and_ravi, email, code) -> None:
    asha, _ = asha_and_ravi
    res = asha.post("/api/transfers/preview", json={"to_email": email}, headers=csrf_headers(asha))
    assert res.json()["error"]["code"] == code


def test_sending_is_rate_limited_so_it_cant_probe_emails(asha_and_ravi, monkeypatch) -> None:
    """POST /transfers answers 404 (no account) vs 422 (no money), so it leaks which emails exist.
    Failed attempts must count, or the preview limit could be bypassed through this endpoint."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "transfer_limit_per_user", 3)
    asha, _ = asha_and_ravi
    codes = [send(asha, f"probe{i}@example.com", 1).status_code for i in range(4)]
    assert codes == [404, 404, 404, 429]
    assert send(asha, "ravi@example.com", 1).status_code == 429  # a real payment waits too


def test_preview_is_rate_limited(asha_and_ravi, monkeypatch) -> None:
    """Stops someone scraping which emails have accounts."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "preview_limit_per_user", 3)
    asha, _ = asha_and_ravi
    codes = [
        asha.post("/api/transfers/preview", json={"to_email": f"p{i}@example.com"}, headers=csrf_headers(asha)).status_code
        for i in range(4)
    ]
    assert codes == [404, 404, 404, 429]

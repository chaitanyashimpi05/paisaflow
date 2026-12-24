"""Helpers for driving the API like the real frontend does."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cookies import CSRF_COOKIE, CSRF_HEADER

DEFAULT_PASSWORD = "correct-horse-42"


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Copy the CSRF cookie into the header, like the frontend's fetch wrapper will. Fetches one if missing."""
    token = client.cookies.get(CSRF_COOKIE)
    if token is None:
        token = client.get("/api/auth/csrf").json()["csrf_token"]
    return {CSRF_HEADER: token}


def signup(client: TestClient, email: str, password: str = DEFAULT_PASSWORD, name: str = "Asha Rao"):
    return client.post(
        "/api/auth/signup",
        json={"name": name, "email": email, "password": password},
        headers=csrf_headers(client),
    )


def login(client: TestClient, email: str, password: str = DEFAULT_PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=csrf_headers(client))


def logout(client: TestClient):
    return client.post("/api/auth/logout", headers=csrf_headers(client))


def new_key() -> str:
    return uuid.uuid4().hex


def topup(client: TestClient, amount_paise, key: str | None = None):
    return client.post(
        "/api/wallet/topup",
        json={"amount_paise": amount_paise},
        headers={**csrf_headers(client), "Idempotency-Key": key or new_key()},
    )


def send(client: TestClient, to_email: str, amount_paise, note: str | None = None, key: str | None = None):
    body = {"to_email": to_email, "amount_paise": amount_paise}
    if note is not None:
        body["note"] = note
    return client.post(
        "/api/transfers", json=body, headers={**csrf_headers(client), "Idempotency-Key": key or new_key()}
    )


def balance(client: TestClient) -> int:
    return client.get("/api/wallet").json()["balance_paise"]


def assert_books_balance(db: Session) -> None:
    """The money invariants, checked straight in the database:
    - all wallets together (system wallet included) hold exactly 0: money is only moved, never created
    - all ledger lines sum to 0
    - every wallet's balance equals the sum of its own ledger lines
    - every ledger line's stored running balance equals the running sum of that wallet's lines,
      in the order history shows them (created_at, id)
    """
    db.expire_all()
    assert db.scalar(text("SELECT COALESCE(SUM(balance_paise), 0) FROM wallets")) == 0
    assert db.scalar(text("SELECT COALESCE(SUM(amount_paise), 0) FROM ledger_entries")) == 0
    mismatched = db.scalar(
        text(
            "SELECT count(*) FROM wallets w WHERE w.balance_paise <> "
            "COALESCE((SELECT SUM(le.amount_paise) FROM ledger_entries le WHERE le.wallet_id = w.id), 0)"
        )
    )
    assert mismatched == 0
    wrong_running = db.scalar(
        text(
            """
            SELECT count(*) FROM (
                SELECT le.balance_after_paise,
                       SUM(le.amount_paise) OVER (PARTITION BY le.wallet_id ORDER BY t.created_at, t.id) AS running
                FROM ledger_entries le JOIN transactions t ON t.id = le.transaction_id
            ) x WHERE x.balance_after_paise <> x.running
            """
        )
    )
    assert wrong_running == 0, f"{wrong_running} ledger lines show a running balance that doesn't add up"

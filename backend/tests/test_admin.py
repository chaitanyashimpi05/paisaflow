"""Admin pages: who may use them, the fraud review queue, and the system-wide money check."""

import logging

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import cli
from tests.helpers import csrf_headers, send, topup


def set_role(db: Session, email: str, role: str) -> None:
    db.execute(text("UPDATE users SET role = :r WHERE email = :e"), {"r": role, "e": email})
    db.commit()


@pytest.fixture
def admin(make_user, db: Session):
    c = make_user("admin@example.com", name="Priya Admin")
    set_role(db, "admin@example.com", "admin")
    return c


@pytest.fixture
def flagged(make_user):
    """Asha makes two large first-time payments: two open alerts (large_new_receiver)."""
    asha = make_user("asha@example.com", name="Asha Rao")
    make_user("ravi@example.com", name="Ravi Kumar")
    make_user("meera@example.com", name="Meera Iyer")
    topup(asha, 50_000_00)
    send(asha, "ravi@example.com", 10_000_00, note="Laptop")
    send(asha, "meera@example.com", 20_000_00, note="Rent")
    return asha


def review(client, alert_id: int, body=None, with_csrf: bool = True):
    headers = csrf_headers(client) if with_csrf else {}
    return client.patch(f"/api/admin/fraud-alerts/{alert_id}", json=body or {"status": "reviewed"}, headers=headers)


def alerts(client, query: str = "") -> dict:
    res = client.get(f"/api/admin/fraud-alerts{query}")
    assert res.status_code == 200, res.text
    return res.json()


# ---- access ----


def test_regular_users_cannot_use_admin_pages(flagged) -> None:
    asha = flagged
    for res in (asha.get("/api/admin/fraud-alerts"), asha.get("/api/admin/stats"), review(asha, 1)):
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "FORBIDDEN"


def test_admin_pages_need_login(client) -> None:
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/fraud-alerts").status_code == 401


def test_a_demoted_admin_loses_access_immediately(admin, db: Session) -> None:
    assert admin.get("/api/admin/stats").status_code == 200
    set_role(db, "admin@example.com", "user")
    assert admin.get("/api/admin/stats").status_code == 403  # same session, no re-login needed


# ---- the review queue ----


def test_alert_list_shows_who_paid_whom(admin, flagged) -> None:
    items = alerts(admin)["items"]
    assert [i["transaction"]["note"] for i in items] == ["Rent", "Laptop"]  # newest first
    rent = items[0]
    assert rent["reason"] == "large_new_receiver" and rent["status"] == "open"
    assert rent["transaction"]["amount_paise"] == 20_000_00
    assert rent["transaction"]["sender"] == {"name": "Asha Rao", "email": "asha@example.com"}
    assert rent["transaction"]["receiver"] == {"name": "Meera Iyer", "email": "meera@example.com"}
    assert rent["reviewed_by"] is None and rent["reviewed_at"] is None


def test_reviewing_an_alert(admin, flagged) -> None:
    alert_id = alerts(admin)["items"][0]["id"]
    res = review(admin, alert_id)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "reviewed" and body["reviewed_at"] is not None
    assert body["reviewed_by"] == {"name": "Priya Admin", "email": "admin@example.com"}

    assert [i["id"] for i in alerts(admin, "?status=reviewed")["items"]] == [alert_id]
    assert alert_id not in [i["id"] for i in alerts(admin, "?status=open")["items"]]


def test_reviewing_twice_keeps_the_first_reviewer(admin, flagged, make_user, db: Session) -> None:
    """Two admins clicking the same alert: the first one wins, the second gets it back unchanged."""
    second = make_user("second@example.com", name="Second Admin")
    set_role(db, "second@example.com", "admin")
    alert_id = alerts(admin)["items"][0]["id"]
    first = review(admin, alert_id).json()
    again = review(second, alert_id)
    assert again.status_code == 200
    assert again.json() == first


@pytest.mark.parametrize("admin_is", ["sender", "receiver"])
def test_admins_cannot_review_alerts_on_their_own_transfers(admin, make_user, db: Session, admin_is) -> None:
    """Separation of duties: otherwise an admin could quietly clear their own suspicious payment."""
    other = make_user("ravi@example.com", name="Ravi Kumar")
    payer, payee_email = (admin, "ravi@example.com") if admin_is == "sender" else (other, "admin@example.com")
    topup(payer, 50_000_00)
    send(payer, payee_email, 50_000_00)
    alert_id = alerts(admin)["items"][0]["id"]

    res = review(admin, alert_id)
    assert res.status_code == 403 and res.json()["error"]["code"] == "SELF_REVIEW"
    assert alerts(admin, "?status=open")["items"][0]["id"] == alert_id  # still open

    second = make_user("second@example.com", name="Second Admin")
    set_role(db, "second@example.com", "admin")
    assert review(second, alert_id).json()["reviewed_by"]["email"] == "second@example.com"


def test_review_refusals(admin, flagged) -> None:
    alert_id = alerts(admin)["items"][0]["id"]
    assert review(admin, 999_999).json()["error"]["code"] == "ALERT_NOT_FOUND"
    assert review(admin, alert_id, body={"status": "open"}).status_code == 422  # can't re-open
    assert review(admin, alert_id, body={"status": "reviewed", "reviewed_by": 1}).status_code == 422  # mass assignment
    assert review(admin, alert_id, with_csrf=False).status_code == 403
    assert alerts(admin, "?status=open")["items"][0]["id"] == alert_id  # none of those changed anything


def test_alert_pages(admin, flagged) -> None:
    first = alerts(admin, "?limit=1")
    second = alerts(admin, f"?limit=1&cursor={first['next_cursor']}")
    assert second["next_cursor"] is None
    assert first["items"][0]["id"] != second["items"][0]["id"]
    for bad in ("abc", "999999", "0", "-1", "9" * 25, "١٢"):  # the last is Arabic-Indic digits
        assert admin.get(f"/api/admin/fraud-alerts?cursor={bad}").json()["error"]["code"] == "INVALID_CURSOR"


# ---- system totals ----


def test_stats_add_up(admin, flagged) -> None:
    stats = admin.get("/api/admin/stats").json()
    assert stats == {
        "users": 4,
        "transactions": 3,  # 1 top-up + 2 transfers
        "open_alerts": 2,
        "total_user_balance_paise": 50_000_00,
        "system_wallet_balance_paise": -50_000_00,
        "ledger_sum_paise": 0,
        "wallets_out_of_sync": 0,
        "books_balanced": True,
    }


def test_stats_catch_a_tampered_balance(admin, flagged, db: Session) -> None:
    """Someone edits a balance directly in the database, skipping the ledger. The check must notice."""
    db.execute(text("UPDATE wallets SET balance_paise = balance_paise + 100 WHERE user_id = (SELECT id FROM users WHERE email = 'ravi@example.com')"))
    db.commit()
    stats = admin.get("/api/admin/stats").json()
    assert stats["wallets_out_of_sync"] == 1
    assert stats["books_balanced"] is False


def test_stats_report_a_missing_system_wallet_instead_of_crashing(admin, db: Session) -> None:
    db.execute(text("DELETE FROM wallets WHERE is_system"))  # possible only while no money has moved yet
    db.commit()
    try:
        res = admin.get("/api/admin/stats")
        assert res.status_code == 200
        assert res.json()["books_balanced"] is False
    finally:
        db.execute(text("INSERT INTO wallets (is_system, balance_paise) VALUES (true, 0)"))
        db.commit()


# ---- the make-admin command ----


def test_cli_logs_role_changes_and_warns_when_no_admin_is_left(make_user, capsys) -> None:
    make_user("asha@example.com")
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append
    audit = logging.getLogger("paisaflow.admin")
    audit.addHandler(handler)
    old_level, audit.level = audit.level, logging.INFO
    try:
        cli.main(["make-admin", "asha@example.com"])
        cli.main(["remove-admin", "asha@example.com"])
    finally:
        audit.removeHandler(handler)
        audit.setLevel(old_level)
    assert [(r.getMessage(), r.fields["role"]) for r in records] == [("role_changed", "admin"), ("role_changed", "user")]
    assert "no admins left" in capsys.readouterr().err


def test_cli_makes_and_removes_admins(make_user, db: Session, capsys) -> None:
    asha = make_user("asha@example.com")
    assert asha.get("/api/admin/stats").status_code == 403
    assert cli.main(["make-admin", "Asha@Example.com"]) == 0
    assert asha.get("/api/admin/stats").status_code == 200
    assert cli.main(["remove-admin", "asha@example.com"]) == 0
    assert asha.get("/api/admin/stats").status_code == 403
    assert cli.main(["make-admin", "nobody@example.com"]) == 1
    assert "No account" in capsys.readouterr().err

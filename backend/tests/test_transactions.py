"""Transaction history: privacy between users (Rule 8), filters, pagination and CSV export."""

import csv
import io
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.helpers import send, topup


@pytest.fixture
def three_users(make_user):
    """Asha pays Ravi and Meera. Ravi and Meera also pay each other, which Asha must never see."""
    asha = make_user("asha@example.com", name="Asha Rao")
    ravi = make_user("ravi@example.com", name="Ravi Kumar")
    meera = make_user("meera@example.com", name="Meera Iyer")
    topup(asha, 5_000_00)
    topup(ravi, 1_000_00)
    send(asha, "ravi@example.com", 100_00, note="Movie tickets")
    send(asha, "meera@example.com", 200_00, note="Groceries")
    send(ravi, "meera@example.com", 50_00, note="Private between Ravi and Meera")
    return asha, ravi, meera


def _items(client, query: str = "") -> list[dict]:
    res = client.get(f"/api/transactions{query}")
    assert res.status_code == 200, res.text
    return res.json()["items"]


# ---- Rule 8: you only ever see your own ----


def test_history_shows_only_my_transactions(three_users) -> None:
    asha, _, _ = three_users
    notes = {t["note"] for t in _items(asha)}
    assert notes == {None, "Movie tickets", "Groceries"}  # None = her top-up
    assert "Private between Ravi and Meera" not in notes


def test_cannot_open_someone_elses_transaction(three_users) -> None:
    asha, ravi, _ = three_users
    private_id = next(t["id"] for t in _items(ravi) if t["note"] == "Private between Ravi and Meera")
    res = asha.get(f"/api/transactions/{private_id}")
    assert res.status_code == 404  # 404, not 403: Asha can't even learn it exists
    assert res.json()["error"]["code"] == "TRANSACTION_NOT_FOUND"


def test_unknown_and_malformed_ids(three_users) -> None:
    asha, _, _ = three_users
    assert asha.get(f"/api/transactions/{uuid.uuid4()}").status_code == 404
    assert asha.get("/api/transactions/1").status_code == 422  # internal numeric ids are not accepted


def test_csv_export_contains_only_my_rows(three_users) -> None:
    asha, _, _ = three_users
    res = asha.get("/api/transactions/export.csv")
    assert "Private between Ravi and Meera" not in res.text


def test_history_requires_login(client) -> None:
    assert client.get("/api/transactions").status_code == 401
    assert client.get("/api/transactions/export.csv").status_code == 401


# ---- filters ----


def test_filter_by_type_and_direction(three_users) -> None:
    asha, _, meera = three_users
    assert [t["type"] for t in _items(asha, "?type=topup")] == ["topup"]
    assert {t["note"] for t in _items(asha, "?direction=out")} == {"Movie tickets", "Groceries"}
    assert {t["note"] for t in _items(meera, "?direction=in")} == {"Groceries", "Private between Ravi and Meera"}
    assert _items(meera, "?direction=out") == []


def test_search_matches_name_email_or_note(three_users) -> None:
    asha, _, _ = three_users
    assert [t["note"] for t in _items(asha, "?q=meera")] == ["Groceries"]  # counterparty name
    assert [t["note"] for t in _items(asha, "?q=ravi@exa")] == ["Movie tickets"]  # counterparty email
    assert [t["note"] for t in _items(asha, "?q=TICKETS")] == ["Movie tickets"]  # note, any case


def test_search_treats_percent_and_underscore_literally(three_users) -> None:
    asha, _, _ = three_users
    send(asha, "ravi@example.com", 1_00, note="50% share")
    assert [t["note"] for t in _items(asha, "?q=50%25")] == ["50% share"]  # %25 = "%"
    assert _items(asha, "?q=_") == []  # "_" would match every single character if not escaped


def test_date_filters(three_users) -> None:
    asha, _, _ = three_users
    today = asha.get("/api/wallet/summary?days=7").json()["days"][-1]["date"]
    assert len(_items(asha, f"?from={today}&to={today}")) == 3
    assert _items(asha, "?to=2020-01-01") == []
    res = asha.get(f"/api/transactions?from={today}&to=2020-01-01")
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_DATE_RANGE"


# ---- pagination ----


def test_pages_cover_everything_exactly_once_newest_first(make_user, db: Session) -> None:
    asha = make_user("asha@example.com")
    for i in range(7):
        topup(asha, (i + 1) * 100)

    seen, cursor, pages = [], None, 0
    while True:
        res = asha.get("/api/transactions?limit=3" + (f"&cursor={cursor}" if cursor else "")).json()
        seen += [t["amount_paise"] for t in res["items"]]
        pages += 1
        cursor = res["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert seen == [700, 600, 500, 400, 300, 200, 100]


def test_cursor_does_not_reveal_internal_ids(make_user) -> None:
    """The internal id is a platform-wide counter; the cursor must only carry the public UUID."""
    asha = make_user("asha@example.com")
    topup(asha, 100)
    topup(asha, 200)
    page = asha.get("/api/transactions?limit=1").json()
    assert page["next_cursor"] == page["items"][0]["id"]


def test_cannot_page_using_someone_elses_transaction(three_users) -> None:
    asha, ravi, _ = three_users
    private_id = next(t["id"] for t in _items(ravi) if t["note"] == "Private between Ravi and Meera")
    res = asha.get(f"/api/transactions?cursor={private_id}")
    assert res.status_code == 400 and res.json()["error"]["code"] == "INVALID_CURSOR"


@pytest.mark.parametrize("query", ["?to=9999-12-31", "?from=0001-01-01", "?from=1999-12-31"])
def test_extreme_dates_are_a_clean_422_not_a_crash(three_users, query) -> None:
    asha, _, _ = three_users
    for path in ("/api/transactions", "/api/transactions/export.csv"):
        res = asha.get(path + query)
        assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_DATE_RANGE"


def test_each_row_shows_my_running_balance(three_users) -> None:
    """The passbook column: every row shows the viewer's own balance right after that transaction."""
    asha, ravi, meera = three_users
    # Newest first. Asha: +5000 top-up, -100 to Ravi, -200 to Meera.
    assert [t["balance_after_paise"] for t in _items(asha)] == [4_700_00, 4_900_00, 5_000_00]
    # Meera received 200 from Asha, then 50 from Ravi: HER balance, not Asha's, on the shared row.
    assert [t["balance_after_paise"] for t in _items(meera)] == [250_00, 200_00]
    rows = list(csv.DictReader(io.StringIO(asha.get("/api/transactions/export.csv").text)))
    assert [r["balance_after_inr"] for r in rows] == ["4700.00", "4900.00", "5000.00"]


def test_bad_cursor_and_limits(three_users) -> None:
    asha, _, _ = three_users
    assert asha.get("/api/transactions?cursor=garbage!!").json()["error"]["code"] == "INVALID_CURSOR"
    assert asha.get(f"/api/transactions?cursor={uuid.uuid4()}").json()["error"]["code"] == "INVALID_CURSOR"
    assert asha.get("/api/transactions?limit=0").status_code == 422
    assert asha.get("/api/transactions?limit=101").status_code == 422


# ---- CSV ----


def test_csv_export_format(three_users) -> None:
    asha, _, _ = three_users
    res = asha.get("/api/transactions/export.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert res.headers["content-disposition"].startswith('attachment; filename="paisaflow-transactions-')

    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert len(rows) == 3
    by_note = {r["note"]: r for r in rows}
    assert by_note["Groceries"]["amount_inr"] == "-200.00"  # money out is negative
    assert by_note[""]["amount_inr"] == "5000.00"  # the top-up
    assert by_note["Groceries"]["counterparty"] == "Meera Iyer"


def test_csv_blocks_spreadsheet_formula_injection(make_user) -> None:
    """A note like '=HYPERLINK(...)' would run as a formula when the CSV is opened in Excel."""
    asha = make_user("asha@example.com")
    make_user("evil@example.com", name="=cmd|' /C calc'!A0")
    topup(asha, 100_00)
    send(asha, "evil@example.com", 1_00, note='=HYPERLINK("http://evil.example","click")')
    row = next(r for r in csv.DictReader(io.StringIO(asha.get("/api/transactions/export.csv").text)) if r["type"] == "transfer")
    assert row["note"].startswith("'=")
    assert row["counterparty"].startswith("'=")


def test_csv_export_streams_many_rows(make_user, db: Session) -> None:
    """More rows than one batch (500), to prove the batching loop doesn't drop or repeat any."""
    asha = make_user("asha@example.com")
    topup(asha, 1_000_00)
    # Insert 1,200 small transfers straight into the DB (going through the API 1,200 times would be slow).
    db.execute(
        text(
            """
            WITH me AS (SELECT w.id AS wallet, u.id AS uid FROM wallets w JOIN users u ON u.id = w.user_id WHERE u.email = 'asha@example.com'),
                 sys AS (SELECT id AS wallet FROM wallets WHERE is_system),
                 t AS (
                    INSERT INTO transactions (initiated_by_user_id, sender_wallet_id, receiver_wallet_id, amount_paise, type, idempotency_key, request_hash)
                    SELECT me.uid, sys.wallet, me.wallet, 1, 'topup', 'bulk-' || g, 'h' FROM me, sys, generate_series(1, 1200) g
                    RETURNING id, sender_wallet_id, receiver_wallet_id
                 )
            INSERT INTO ledger_entries (transaction_id, wallet_id, amount_paise, balance_after_paise)
            SELECT id, sender_wallet_id, -1, -100000 - row_number() OVER (ORDER BY id) FROM t
            UNION ALL
            SELECT id, receiver_wallet_id, 1, 100000 + row_number() OVER (ORDER BY id) FROM t
            """
        )
    )
    db.commit()
    rows = list(csv.DictReader(io.StringIO(asha.get("/api/transactions/export.csv").text)))
    assert len(rows) == 1201
    assert len({r["transaction_id"] for r in rows}) == 1201

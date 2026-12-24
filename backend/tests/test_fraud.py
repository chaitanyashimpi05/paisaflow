"""Fraud rules: each one fires exactly at its threshold, flags without blocking, and saves or rolls back
together with its transfer."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker
from app.models import User
from app.services import fraud_service, wallet_service
from tests.helpers import assert_books_balance, balance, new_key, send, topup


@pytest.fixture
def asha_and_ravi(make_user):
    asha = make_user("asha@example.com", name="Asha Rao")
    ravi = make_user("ravi@example.com", name="Ravi Kumar")
    assert topup(asha, 50_000_00).status_code == 201  # ₹50,000: the daily maximum
    return asha, ravi


def reasons_for(db: Session, txn_public_id: str) -> list[str]:
    return db.scalars(
        text(
            "SELECT fa.reason FROM fraud_alerts fa JOIN transactions t ON t.id = fa.transaction_id"
            " WHERE t.public_id = :id ORDER BY fa.reason"
        ),
        {"id": txn_public_id},
    ).all()


def send_and_get_reasons(client, db, to_email, amount, key=None) -> list[str]:
    res = send(client, to_email, amount, key=key)
    assert res.status_code in (200, 201), res.text
    return reasons_for(db, res.json()["id"])


def test_an_ordinary_transfer_raises_nothing(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    assert send_and_get_reasons(asha, db, "ravi@example.com", 500_00) == []


def test_top_ups_are_never_flagged(make_user, db: Session) -> None:
    asha = make_user("asha@example.com")
    topup(asha, 50_000_00)
    assert db.scalar(text("SELECT count(*) FROM fraud_alerts")) == 0


# ---- large_amount ----


@pytest.mark.parametrize(("amount", "flagged"), [(50_000_00, True), (49_999_99, False)])
def test_large_amount_threshold(asha_and_ravi, db: Session, amount, flagged) -> None:
    asha, _ = asha_and_ravi
    assert ("large_amount" in send_and_get_reasons(asha, db, "ravi@example.com", amount)) is flagged


def test_one_transfer_can_break_two_rules(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    assert send_and_get_reasons(asha, db, "ravi@example.com", 50_000_00) == ["large_amount", "large_new_receiver"]


# ---- large_new_receiver ----


def test_first_large_payment_to_someone_new_is_flagged_but_not_the_second(asha_and_ravi, db: Session) -> None:
    """The first one also proves the rule ignores the transfer it is checking (which is already in the table):
    if it didn't, every transfer would find "an earlier payment" (itself) and this rule could never fire."""
    asha, _ = asha_and_ravi
    assert send_and_get_reasons(asha, db, "ravi@example.com", 10_000_00) == ["large_new_receiver"]
    assert send_and_get_reasons(asha, db, "ravi@example.com", 10_000_00) == []


def test_just_under_the_new_receiver_threshold(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    assert send_and_get_reasons(asha, db, "ravi@example.com", 9_999_99) == []


def test_an_earlier_small_payment_means_the_receiver_is_not_new(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    send(asha, "ravi@example.com", 1_00)
    assert send_and_get_reasons(asha, db, "ravi@example.com", 10_000_00) == []


def test_being_paid_by_someone_doesnt_make_them_known(asha_and_ravi, db: Session) -> None:
    """Direction matters: Ravi paying Asha says nothing about Asha paying Ravi."""
    asha, ravi = asha_and_ravi
    send(asha, "ravi@example.com", 100_00)  # Asha has paid Ravi...
    topup(ravi, 20_000_00)
    # ...but Ravi has never paid Asha, so his first large payment to her is flagged.
    assert send_and_get_reasons(ravi, db, "asha@example.com", 10_000_00) == ["large_new_receiver"]


# ---- velocity ----


def test_velocity_flags_the_fifth_transfer_in_a_minute(asha_and_ravi, make_user, db: Session) -> None:
    asha, _ = asha_and_ravi
    make_user("meera@example.com")
    # Spread over two receivers: velocity is about the sender, not about who receives.
    flagged = [
        "velocity" in send_and_get_reasons(asha, db, ("ravi@example.com", "meera@example.com")[i % 2], 1_00)
        for i in range(6)
    ]
    assert flagged == [False, False, False, False, True, True]


def test_velocity_counts_only_the_senders_own_transfers(asha_and_ravi, db: Session) -> None:
    asha, ravi = asha_and_ravi
    topup(ravi, 1_000_00)
    for _ in range(4):
        send(ravi, "asha@example.com", 1_00)  # Ravi's transfers must not count towards Asha's
    assert "velocity" not in send_and_get_reasons(asha, db, "ravi@example.com", 1_00)


# ---- flag, never block ----


def test_flagged_transfer_still_goes_through_and_the_user_isnt_told(asha_and_ravi, db: Session) -> None:
    asha, ravi = asha_and_ravi
    res = send(asha, "ravi@example.com", 50_000_00)
    assert res.status_code == 201
    assert balance(asha) == 0 and balance(ravi) == 50_000_00
    # The response looks exactly like an unflagged one: no hint about the thresholds.
    normal = send(ravi, "asha@example.com", 1_00).json()
    assert set(res.json()) == set(normal)
    assert len(reasons_for(db, res.json()["id"])) == 2
    assert_books_balance(db)


def test_a_retried_transfer_doesnt_duplicate_its_alerts(asha_and_ravi, db: Session) -> None:
    asha, _ = asha_and_ravi
    key = new_key()
    send(asha, "ravi@example.com", 10_000_00, key=key)
    send(asha, "ravi@example.com", 10_000_00, key=key)
    assert db.scalar(text("SELECT count(*) FROM fraud_alerts")) == 1


def test_alerts_roll_back_with_a_failed_transfer(asha_and_ravi, db: Session, monkeypatch) -> None:
    """A crash after the alerts were written but before COMMIT: no transfer AND no orphan alert."""
    asha, ravi = asha_and_ravi
    real_check = fraud_service.check_transfer

    def check_then_crash(*args, **kwargs):
        assert real_check(*args, **kwargs) == ["large_amount", "large_new_receiver"]
        raise RuntimeError("simulated crash before commit")

    monkeypatch.setattr(fraud_service, "check_transfer", check_then_crash)
    asha_id = db.scalar(select(User.id).where(User.email == "asha@example.com"))
    with get_sessionmaker()() as session, pytest.raises(RuntimeError, match="before commit"):
        wallet_service.transfer(
            session, user_id=asha_id, to_email="ravi@example.com", amount_paise=50_000_00, note=None, idempotency_key=new_key()
        )

    assert db.scalar(text("SELECT count(*) FROM fraud_alerts")) == 0
    assert db.scalar(text("SELECT count(*) FROM transactions WHERE type = 'transfer'")) == 0
    assert balance(asha) == 50_000_00 and balance(ravi) == 0

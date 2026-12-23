"""The database itself must refuse invalid money data, even if application code has a bug.

Each test writes directly through the ORM (no service layer) and checks that Postgres says no.
Each "rejected" test has a matching "allowed" case, so we know the constraint isn't rejecting everything.
"""

import pytest
from sqlalchemy import delete, insert, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import LedgerEntry, Transaction, User, Wallet
from tests.factories import add_entries, make_transaction, make_user, system_wallet

# ---------- wallets (Rule 4) ----------


def test_user_wallet_cannot_go_negative(db: Session) -> None:
    _, wallet = make_user(db, balance_paise=100)
    with pytest.raises(IntegrityError, match="ck_wallets_balance_non_negative"):
        db.execute(update(Wallet).where(Wallet.id == wallet.id).values(balance_paise=-1))


def test_user_wallet_can_be_exactly_zero(db: Session) -> None:
    _, wallet = make_user(db, balance_paise=100)
    db.execute(update(Wallet).where(Wallet.id == wallet.id).values(balance_paise=0))
    db.commit()


def test_system_wallet_may_go_negative(db: Session) -> None:
    sys_wallet = system_wallet(db)
    db.execute(update(Wallet).where(Wallet.id == sys_wallet.id).values(balance_paise=-5_000_00))
    db.commit()
    db.refresh(sys_wallet)
    assert sys_wallet.balance_paise == -5_000_00


def test_only_one_system_wallet_can_exist(db: Session) -> None:
    with pytest.raises(IntegrityError, match="uq_wallets_single_system"):
        db.execute(insert(Wallet).values(is_system=True, user_id=None))


def test_non_system_wallet_needs_an_owner(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_wallets_owner"):
        db.execute(insert(Wallet).values(is_system=False, user_id=None))


def test_one_wallet_per_user(db: Session) -> None:
    user, _ = make_user(db)
    with pytest.raises(IntegrityError, match="uq_wallets_user_id"):
        db.execute(insert(Wallet).values(user_id=user.id))


# ---------- users ----------


def test_email_is_unique_ignoring_case(db: Session) -> None:
    make_user(db, email="asha@example.com")
    with pytest.raises(IntegrityError, match="uq_users_email"):
        make_user(db, email="ASHA@Example.com")


def test_role_must_be_user_or_admin(db: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_users_role"):
        db.execute(insert(User).values(name="X", email="x@example.com", password_hash="h", role="superuser"))


# ---------- transactions (Rules 6 and 7) ----------


def test_self_transfer_rejected(db: Session) -> None:
    user, wallet = make_user(db)
    with pytest.raises(IntegrityError, match="ck_transactions_not_self"):
        make_transaction(db, user, wallet, wallet, 100)


@pytest.mark.parametrize("amount", [0, -1, -10_000])
def test_zero_or_negative_amount_rejected(db: Session, amount: int) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    with pytest.raises(IntegrityError, match="ck_transactions_amount_positive"):
        make_transaction(db, user, a, b, amount)


def test_idempotency_key_unique_per_user(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    make_transaction(db, user, a, b, 100, idempotency_key="key-1")
    with pytest.raises(IntegrityError, match="uq_transactions_user_idem_key"):
        make_transaction(db, user, a, b, 100, idempotency_key="key-1")


def test_same_idempotency_key_allowed_for_different_users(db: Session) -> None:
    alice, a = make_user(db)
    bob, b = make_user(db)
    make_transaction(db, alice, a, b, 100, idempotency_key="shared-key")
    make_transaction(db, bob, b, a, 100, idempotency_key="shared-key")  # no error


# ---------- ledger must match the transaction (Rule 3), checked at COMMIT ----------


def test_balanced_ledger_commits(db: Session) -> None:
    """The control case: a correct transfer is accepted."""
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500), (b, 500))
    db.commit()


def test_topup_from_system_wallet_commits(db: Session) -> None:
    user, wallet = make_user(db)
    sys_wallet = system_wallet(db)
    txn = make_transaction(db, user, sys_wallet, wallet, 10_000, type_="topup")
    add_entries(db, txn, (sys_wallet, -10_000), (wallet, 10_000))
    db.commit()


def test_transaction_with_zero_entries_rejected_at_commit(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    make_transaction(db, user, a, b, 500)
    with pytest.raises(IntegrityError, match="0 entries"):
        db.commit()


def test_transaction_with_one_entry_rejected(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500))
    with pytest.raises(IntegrityError, match="ledger for transaction"):
        db.commit()


def test_entries_summing_to_zero_but_wrong_amount_rejected(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -400), (b, 400))  # sums to 0, but the transaction says 500
    with pytest.raises(IntegrityError, match="ledger for transaction"):
        db.commit()


def test_entries_on_wrong_wallet_rejected(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    _, c = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500), (c, 500))  # money went to c, not the receiver b
    with pytest.raises(IntegrityError, match="ledger for transaction"):
        db.commit()


def test_extra_entries_rejected_even_if_they_sum_to_zero(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500), (b, 500), (b, 100), (a, -100))
    with pytest.raises(IntegrityError, match="4 entries"):
        db.commit()


def test_entry_added_to_committed_transaction_rejected(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500), (b, 500))
    db.commit()

    add_entries(db, txn, (b, 1))
    with pytest.raises(IntegrityError, match="ledger for transaction"):
        db.commit()


def test_zero_amount_ledger_entry_rejected(db: Session) -> None:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    with pytest.raises(IntegrityError, match="ck_ledger_entries_amount_non_zero"):
        add_entries(db, txn, (a, 0))


# ---------- history is append-only ----------


def _committed_transfer(db: Session) -> Transaction:
    user, a = make_user(db)
    _, b = make_user(db)
    txn = make_transaction(db, user, a, b, 500)
    add_entries(db, txn, (a, -500), (b, 500))
    db.commit()
    return txn


def test_ledger_entries_cannot_be_updated(db: Session) -> None:
    txn = _committed_transfer(db)
    with pytest.raises(IntegrityError, match="append-only"):
        db.execute(update(LedgerEntry).where(LedgerEntry.transaction_id == txn.id).values(amount_paise=1))


def test_ledger_entries_cannot_be_deleted(db: Session) -> None:
    txn = _committed_transfer(db)
    with pytest.raises(IntegrityError, match="append-only"):
        db.execute(delete(LedgerEntry).where(LedgerEntry.transaction_id == txn.id))


def test_transaction_amount_cannot_be_changed(db: Session) -> None:
    txn = _committed_transfer(db)
    with pytest.raises(IntegrityError, match="only transactions.status"):
        db.execute(update(Transaction).where(Transaction.id == txn.id).values(amount_paise=1))


def test_transaction_cannot_be_deleted(db: Session) -> None:
    txn = _committed_transfer(db)
    with pytest.raises(IntegrityError, match="cannot be deleted"):
        db.execute(delete(Transaction).where(Transaction.id == txn.id))


def test_transaction_status_may_be_rewritten(db: Session) -> None:
    """The guard leaves `status` editable on purpose (for a future 'reversed' state)."""
    txn = _committed_transfer(db)
    db.execute(update(Transaction).where(Transaction.id == txn.id).values(status="completed"))
    db.commit()


def test_money_columns_are_bigint(db: Session) -> None:
    """Rule 1: integer paise everywhere. Catch someone changing a column to numeric/float later."""
    rows = db.execute(
        text(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE column_name IN ('balance_paise', 'amount_paise') AND table_schema = 'public'"
        )
    ).all()
    assert {(t, c) for t, c, _ in rows} == {
        ("wallets", "balance_paise"),
        ("transactions", "amount_paise"),
        ("ledger_entries", "amount_paise"),
    }
    assert all(dtype == "bigint" for _, _, dtype in rows)

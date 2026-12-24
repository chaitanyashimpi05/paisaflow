"""Many requests at the same moment, against the real database.

These call the service layer from real threads (each with its own DB session and connection), the same
way the web server's thread pool does. That skips the HTTP rate limiter on purpose: the point is to
hammer the locking, not the limiter.
"""

import random
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.services import wallet_service
from tests import factories
from tests.helpers import assert_books_balance, new_key

WORKERS = 20  # the engine pool allows 10 + 20 overflow connections, so every worker gets its own


def make_funded_users(db: Session, count: int, paise_each: int) -> list[tuple[int, str]]:
    """Users whose money came in through a real top-up, so the ledger matches from the start."""
    users = []
    for i in range(count):
        user, _ = factories.make_user(db, email=f"user{i}@example.com", name=f"User {i}")
        users.append((user.id, user.email))
    db.commit()
    for user_id, _ in users:
        with get_sessionmaker()() as s:
            wallet_service.topup(s, user_id=user_id, amount_paise=paise_each, idempotency_key=new_key())
    return users


def run_together(jobs, fn):
    """Run fn(job) for every job on WORKERS threads, released at the same instant by a barrier."""
    barrier = threading.Barrier(min(WORKERS, len(jobs)))

    def task(job):
        if len(jobs) <= WORKERS:
            barrier.wait(timeout=10)
        with get_sessionmaker()() as session:
            return fn(session, job)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(task, jobs))  # re-raises any unexpected exception (e.g. a deadlock) here


def transfer_outcome(session, user_id, to_email, amount, key=None):
    try:
        result = wallet_service.transfer(
            session, user_id=user_id, to_email=to_email, amount_paise=amount, note=None, idempotency_key=key or new_key()
        )
        return ("ok", result.transaction.id, result.replayed)
    except AppError as e:
        return (e.code, None, None)


def user_balances(db: Session) -> list[int]:
    return db.scalars(text("SELECT balance_paise FROM wallets WHERE NOT is_system")).all()


def test_100_concurrent_transfers_conserve_money(db: Session) -> None:
    start_each = 1_000_00
    users = make_funded_users(db, 10, start_each)
    rng = random.Random(42)  # seeded: the same "random" jobs every run
    jobs = []
    for _ in range(100):
        sender, receiver = rng.sample(users, 2)
        jobs.append((sender[0], receiver[1], rng.randint(1, 600_00)))  # big enough that some must fail

    outcomes = Counter(
        code for code, _, _ in run_together(jobs, lambda s, j: transfer_outcome(s, j[0], j[1], j[2]))
    )

    assert set(outcomes) <= {"ok", "INSUFFICIENT_FUNDS"}, outcomes  # nothing else, no crashes
    assert outcomes["ok"] > 0 and outcomes["INSUFFICIENT_FUNDS"] > 0  # proves the balance check was hit
    balances = user_balances(db)
    assert sum(balances) == 10 * start_each  # not one paisa created or lost
    assert min(balances) >= 0  # Rule 4
    assert db.scalar(text("SELECT count(*) FROM transactions WHERE type = 'transfer'")) == outcomes["ok"]
    assert_books_balance(db)


def test_transfers_in_both_directions_at_once_dont_deadlock(db: Session) -> None:
    """A->B and B->A at the same instant. Locking wallets in id order means nobody waits in a circle."""
    (a_id, a_email), (b_id, b_email) = make_funded_users(db, 2, 1_000_00)
    jobs = [(a_id, b_email) if i % 2 == 0 else (b_id, a_email) for i in range(WORKERS)]
    for _ in range(5):  # 5 rounds of 20 simultaneous transfers
        outcomes = run_together(jobs, lambda s, j: transfer_outcome(s, j[0], j[1], 1_00))
        assert all(code == "ok" for code, _, _ in outcomes), outcomes
    assert user_balances(db) == [1_000_00, 1_000_00]  # 50 each way: back where they started
    assert_books_balance(db)


def test_the_same_request_sent_10_times_at_once_moves_money_once(db: Session) -> None:
    (a_id, _), (_, b_email) = make_funded_users(db, 2, 1_000_00)
    key = new_key()
    outcomes = run_together(list(range(10)), lambda s, _: transfer_outcome(s, a_id, b_email, 300_00, key=key))

    assert all(code == "ok" for code, _, _ in outcomes)
    assert len({txn_id for _, txn_id, _ in outcomes}) == 1  # everybody got the same transaction back
    assert sorted(replayed for _, _, replayed in outcomes) == [False] + [True] * 9  # one did it, nine replayed
    assert sorted(user_balances(db)) == [700_00, 1_300_00]
    assert_books_balance(db)


def test_the_same_key_with_different_amounts_at_once(db: Session) -> None:
    (a_id, _), (_, b_email) = make_funded_users(db, 2, 1_000_00)
    key = new_key()
    outcomes = Counter(
        code for code, _, _ in run_together(list(range(1, 11)), lambda s, amt: transfer_outcome(s, a_id, b_email, amt, key=key))
    )
    assert outcomes == {"ok": 1, "IDEMPOTENCY_KEY_REUSED": 9}
    assert db.scalar(text("SELECT count(*) FROM transactions WHERE type = 'transfer'")) == 1
    assert_books_balance(db)


def test_parallel_top_ups_cannot_beat_the_daily_limit(db: Session) -> None:
    """5 x ₹20,000 at the same instant against a ₹50,000 limit: exactly 2 may succeed."""
    assert get_settings().topup_daily_limit_paise == 50_000_00
    user, _ = factories.make_user(db, email="asha@example.com")
    db.commit()

    def try_topup(session, _):
        try:
            wallet_service.topup(session, user_id=user.id, amount_paise=20_000_00, idempotency_key=new_key())
            return "ok"
        except AppError as e:
            return e.code

    assert Counter(run_together(list(range(5)), try_topup)) == {"ok": 2, "DAILY_TOPUP_LIMIT": 3}
    assert user_balances(db) == [40_000_00]
    assert_books_balance(db)


def test_parallel_first_payments_raise_one_new_receiver_alert(db: Session) -> None:
    """5 large payments to the same new person at once. Only the first is to a 'new' receiver;
    the fraud check runs under the wallet locks, so the other four see the first one."""
    (a_id, _), (_, b_email) = make_funded_users(db, 2, 50_000_00)
    outcomes = run_together(list(range(5)), lambda s, _: transfer_outcome(s, a_id, b_email, 10_000_00))
    assert all(code == "ok" for code, _, _ in outcomes)
    reasons = Counter(db.scalars(text("SELECT reason FROM fraud_alerts")).all())
    assert reasons["large_new_receiver"] == 1
    assert reasons["velocity"] == 1  # the 5th transfer in the minute


@pytest.fixture(autouse=True)
def _pool_is_big_enough() -> None:
    s = get_settings()
    assert s.db_pool_size + s.db_max_overflow >= WORKERS, "each worker needs its own connection"

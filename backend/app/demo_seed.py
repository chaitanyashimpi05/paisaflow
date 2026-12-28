"""Demo data: five people and a month of history, for trying PaisaFlow and for screenshots.

    python -m app.cli seed-demo                       # prints the logins (one random password for all)
    python -m app.cli seed-demo --password <choose>   # or pick the password yourself

It refuses to run in production, and on a database that already has transactions.

Why the past month isn't simply sent through wallet_service:
- Live payments are always stamped with the current time, on purpose (see
  wallet_service._insert_transaction), and the database refuses to change created_at later.
  So the history is inserted here with its own timestamps, oldest first, in ONE database
  transaction that holds the wallet locks. The same constraints and deferred ledger triggers
  check every row exactly as they check live payments, and the books are reconciled
  (admin_service.stats plus a running-balance check) before anything is committed.
- Back-dated rows only give a correct passbook when nothing newer is in the ledger already
  (the system wallet's running balance must follow real time order). Hence "empty database only".
- Today's activity then goes through the real code path (wallet_service.topup / transfer and
  admin_service.review_alert), so idempotency keys, fraud rules and admin review behave exactly
  as they do for real users.
"""

from __future__ import annotations

import random
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.money import IST, today_ist
from app.core.security import hash_password
from app.models import FraudAlert, LedgerEntry, Transaction, User, Wallet
from app.services import admin_service, fraud_service, idempotency, wallet_service

HISTORY_DAYS = 29  # the dashboard chart shows 30 days: these plus today

# (name, email, role). example.com is reserved for examples, so these can never be real people's emails.
PEOPLE = [
    ("Asha Rao", "asha@example.com", "user"),
    ("Ravi Kumar", "ravi@example.com", "user"),
    ("Meera Iyer", "meera@example.com", "user"),
    ("Kabir Singh", "kabir@example.com", "user"),
    ("Priya Nair", "priya@example.com", "admin"),
]

NOTES = [
    "Chai and samosas",
    "Movie tickets",
    "Rent share",
    "Cab from the airport",
    "Dinner on Friday",
    "Groceries",
    "Electricity bill, split three ways",
    "Birthday gift for Anu",
    "Concert tickets",
    "Train tickets to Pune",
    "Book club snacks",
    "Football turf booking",
    "Lunch",
    "Auto fare",
    "Coffee",
    "Wi-Fi bill",
    "Diwali sweets",
    None,
    None,
    None,
]
LONG_NOTE = "Goa trip: my share of the villa for three nights, the scooters, the boat ride on Sunday and the dinner at the beach shack"

# Everyday payment sizes in paise, mostly small, like real person-to-person payments.
SMALL_AMOUNTS = [80_00, 120_00, 150_00, 180_00, 220_00, 249_50, 300_00, 350_00, 420_00, 480_00, 650_00, 799_00]
LARGER_AMOUNTS = [1_000_00, 1_250_00, 1_800_00, 2_400_00, 3_200_00, 4_500_00]


class SeedError(Exception):
    """A reason not to seed, worded for the person running the command."""


@dataclass(frozen=True)
class DemoAccount:
    name: str
    email: str
    role: str
    balance_paise: int


@dataclass(frozen=True)
class SeedResult:
    password: str
    accounts: list[DemoAccount]
    transactions: int
    open_alerts: int


@dataclass(frozen=True)
class _Planned:
    at: datetime
    kind: str  # "topup" | "transfer"
    sender: str | None  # email; None = the system wallet (top-ups)
    receiver: str
    amount_paise: int
    note: str | None = None


def _at(day, hour: int, minute: int) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=IST)


def _plan_history(rng: random.Random, today) -> list[_Planned]:
    """The past month, as a list of planned transactions (not yet checked against balances)."""
    regulars = [email for _, email, role in PEOPLE if role == "user"]
    asha, ravi, meera, kabir = regulars
    plan: list[_Planned] = []
    for offset in range(HISTORY_DAYS, 0, -1):
        day = today - timedelta(days=offset)
        if offset == HISTORY_DAYS:  # everyone starts with some demo money
            plan += [_Planned(_at(day, 9, 5 + i * 7), "topup", None, who, 20_000_00) for i, who in enumerate(regulars)]
        for who in regulars:
            if rng.random() < 0.12:
                plan.append(_Planned(_at(day, rng.randint(8, 11), rng.randint(0, 59)), "topup", None, who, rng.choice([2_000_00, 5_000_00, 10_000_00])))
        for _ in range(rng.randint(1, 3)):
            sender, receiver = rng.sample(regulars, 2)
            # Keep these two pairs "new" until their big payment below, so the new-receiver rule has something to find.
            if (sender, receiver) in ((asha, kabir), (ravi, meera)):
                continue
            amount = rng.choice(LARGER_AMOUNTS) if rng.random() < 0.2 else rng.choice(SMALL_AMOUNTS)
            plan.append(_Planned(_at(day, rng.randint(12, 22), rng.randint(0, 59)), "transfer", sender, receiver, amount, rng.choice(NOTES)))
        # A few planned moments that make the admin page and long-text layouts worth looking at.
        if offset == 12:
            plan.append(_Planned(_at(day, 10, 15), "topup", None, ravi, 50_000_00))
        if offset == 11:
            plan.append(_Planned(_at(day, 10, 40), "topup", None, ravi, 30_000_00))
        if offset == 10:  # large_amount + large_new_receiver
            plan.append(_Planned(_at(day, 19, 40), "transfer", ravi, meera, 60_000_00, "Deposit for the new flat"))
        if offset == 7:
            plan.append(_Planned(_at(day, 9, 30), "topup", None, asha, 10_000_00))
        if offset == 6:  # large_new_receiver
            plan.append(_Planned(_at(day, 18, 5), "transfer", asha, kabir, 15_000_00, "Laptop repair"))
        if offset == 3:
            plan.append(_Planned(_at(day, 21, 10), "transfer", kabir, asha, 3_860_50, LONG_NOTE))
    plan.sort(key=lambda p: p.at)
    return plan


def _insert_history(db: Session, plan: list[_Planned], users: dict[str, User], wallets: dict[str, Wallet], system: Wallet) -> int:
    """Write each planned transaction, oldest first. Skips a payment the sender couldn't afford at that moment."""
    written = 0
    for p in plan:
        sender = system if p.sender is None else wallets[p.sender]
        receiver = wallets[p.receiver]
        if not sender.is_system and sender.balance_paise < p.amount_paise:
            continue  # history must never show a user wallet below zero, not even for one line
        initiator = users[p.receiver if p.kind == "topup" else p.sender]
        details = (
            {"type": "topup", "amount_paise": p.amount_paise}
            if p.kind == "topup"
            else {"type": "transfer", "to_email": p.receiver, "amount_paise": p.amount_paise, "note": p.note}
        )
        txn = Transaction(
            initiated_by_user_id=initiator.id,
            sender_wallet_id=sender.id,
            receiver_wallet_id=receiver.id,
            amount_paise=p.amount_paise,
            type=p.kind,
            note=p.note,
            idempotency_key=f"demo-{uuid.uuid4()}",
            request_hash=idempotency.request_hash(**details),
            created_at=p.at,
        )
        db.add(txn)
        db.flush()
        sender.balance_paise -= p.amount_paise
        receiver.balance_paise += p.amount_paise
        db.add_all(
            [
                LedgerEntry(transaction_id=txn.id, wallet_id=sender.id, amount_paise=-p.amount_paise, balance_after_paise=sender.balance_paise, created_at=p.at),
                LedgerEntry(transaction_id=txn.id, wallet_id=receiver.id, amount_paise=p.amount_paise, balance_after_paise=receiver.balance_paise, created_at=p.at),
            ]
        )
        db.flush()  # the balance CHECK constraint fires here, not only at the end
        if p.kind == "transfer":
            # The real fraud rules. Velocity looks at the last minute of *now*, so only today's burst can trip it.
            fraud_service.check_transfer(
                db, txn_id=txn.id, sender_wallet_id=sender.id, receiver_wallet_id=receiver.id, amount_paise=p.amount_paise
            )
        written += 1
    return written


# Every ledger line's stored running balance must equal the sum of that wallet's lines up to it, in time order.
_RUNNING_BALANCE_MISMATCHES = text(
    """
    SELECT count(*) FROM (
        SELECT le.balance_after_paise,
               SUM(le.amount_paise) OVER (PARTITION BY le.wallet_id ORDER BY t.created_at, t.id) AS running
        FROM ledger_entries le JOIN transactions t ON t.id = le.transaction_id
    ) lines
    WHERE balance_after_paise <> running
    """
)


def _books_problem(db: Session) -> str | None:
    stats = admin_service.stats(db)
    mismatches = db.scalar(_RUNNING_BALANCE_MISMATCHES)
    if stats.books_balanced and not mismatches:
        return None
    return f"books balanced: {stats.books_balanced}, running-balance mismatches: {mismatches}"


def _new_key() -> str:
    """A fresh idempotency key per payment, as the browser makes one per payment attempt."""
    return str(uuid.uuid4())


def seed_demo(db: Session, *, password: str | None = None, rng_seed: int = 2026) -> SeedResult:
    """Create the demo accounts and their history. Same seed, same amounts and notes (dates follow today)."""
    if get_settings().app_env == "production":
        raise SeedError("Refusing to add demo accounts in production (APP_ENV=production).")
    if password is not None and not 8 <= len(password) <= 128:
        raise SeedError("Choose a password of 8 to 128 characters, like the sign-up form asks for.")
    emails = [email for _, email, _ in PEOPLE]
    taken = db.scalars(select(User.email).where(User.email.in_(emails))).all()
    if taken:
        raise SeedError(f"Demo accounts already exist ({', '.join(sorted(taken))}). Seed a fresh database instead.")
    if db.scalar(select(func.count()).select_from(Transaction)):
        raise SeedError(
            "This database already has transactions. Demo history is back-dated, so it needs an empty database "
            "(see the README: 'Demo data')."
        )

    password = password or secrets.token_urlsafe(9)
    password_hash = hash_password(password)  # one hash for all: Argon2 is slow on purpose
    today = today_ist()
    joined = _at(today - timedelta(days=HISTORY_DAYS + 1), 8, 0)

    try:
        # 1. People and wallets.
        users = {email: User(name=name, email=email, role=role, password_hash=password_hash, created_at=joined) for name, email, role in PEOPLE}
        db.add_all(users.values())
        db.flush()
        wallet_rows = {email: Wallet(user_id=u.id, created_at=joined) for email, u in users.items()}
        db.add_all(wallet_rows.values())
        db.flush()

        # 2. Lock every wallet involved, in id order (Rule 5). Mostly this stops live top-ups touching
        #    the system wallet while its history is being written.
        system_id = wallet_service.system_wallet_id(db)
        locked = wallet_service._lock_wallets(db, system_id, *(w.id for w in wallet_rows.values()))
        wallets = {email: locked[w.id] for email, w in wallet_rows.items()}
        # Checked again now that the system wallet is locked: a top-up that committed after the first check
        # would sit between the back-dated rows and break the running balances.
        if db.scalar(select(func.count()).select_from(Transaction)):
            raise SeedError("Someone added money while the demo data was being prepared. Nothing was saved; seed a fresh database.")

        # 3. The past month, then reconcile before committing anything.
        _insert_history(db, _plan_history(random.Random(rng_seed), today), users, wallets, locked[system_id])
        problem = _books_problem(db)
        if problem:
            raise SeedError(f"The demo history didn't reconcile ({problem}). Nothing was saved.")
        db.commit()
    except BaseException:
        db.rollback()
        raise

    # 4. Today, through the same functions the API calls (each one commits on its own).
    asha, ravi, meera = (users[e].id for e in ("asha@example.com", "ravi@example.com", "meera@example.com"))
    wallet_service.topup(db, user_id=asha, amount_paise=5_000_00, idempotency_key=_new_key())
    wallet_service.transfer(db, user_id=ravi, to_email="asha@example.com", amount_paise=350_00, note="Chai and samosas", idempotency_key=_new_key())
    # Five quick payments from one person: the velocity rule flags the fifth.
    for to, amount, note in [
        ("asha@example.com", 1_200_00, "Goa trip: villa share"),
        ("ravi@example.com", 1_200_00, "Goa trip: villa share"),
        ("kabir@example.com", 1_200_00, "Goa trip: villa share"),
        ("asha@example.com", 450_00, "Goa trip: boat ride"),
        ("ravi@example.com", 450_00, "Goa trip: boat ride"),
    ]:
        wallet_service.transfer(db, user_id=meera, to_email=to, amount_paise=amount, note=note, idempotency_key=_new_key())
    # The admin has already looked at the oldest alert, so both tabs of the admin page have something in them.
    oldest = db.scalar(select(FraudAlert.id).order_by(FraudAlert.id).limit(1))
    if oldest is not None:
        admin_service.review_alert(db, alert_id=oldest, admin_id=users["priya@example.com"].id)

    problem = _books_problem(db)
    if problem:  # can't happen unless a live code path is broken: say so loudly, the data is already saved
        raise SeedError(f"The books don't balance after today's demo payments ({problem}). Check the admin page.")
    accounts = [
        DemoAccount(name, email, role, db.scalar(select(Wallet.balance_paise).where(Wallet.user_id == users[email].id)))
        for name, email, role in PEOPLE
    ]
    stats = admin_service.stats(db)
    return SeedResult(password=password, accounts=accounts, transactions=stats.transactions, open_alerts=stats.open_alerts)

"""Reading money history: list with filters, one transaction, CSV export, daily chart data.

Rule 8: every query here is scoped to ONE wallet, the logged-in user's, passed in by the route
from the session. A transaction is visible only if that wallet is its sender or receiver.
"""

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, case, literal, or_, select, text, tuple_
from sqlalchemy.orm import Session, aliased

from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.money import IST, ist_midnight_utc, paise_to_rupees
from app.models import LedgerEntry, Transaction, User, Wallet
from app.schemas.wallet import Counterparty, SummaryDay, TransactionOut

SYSTEM_NAME = "PaisaFlow demo money"


@dataclass(frozen=True)
class Filters:
    q: str | None = None
    type: Literal["topup", "transfer"] | None = None
    direction: Literal["in", "out"] | None = None
    date_from: date | None = None
    date_to: date | None = None  # inclusive


def _escape_like(value: str) -> str:
    """So a search for '50%' means the text '50%', not '50 followed by anything'."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _base_query(wallet_id: int, filters: Filters) -> Select:
    other_wallet = aliased(Wallet)
    other_user = aliased(User)
    my_line = aliased(LedgerEntry)
    is_outgoing = Transaction.sender_wallet_id == wallet_id
    other_wallet_id = case((is_outgoing, Transaction.receiver_wallet_id), else_=Transaction.sender_wallet_id)

    stmt = (
        select(
            Transaction,
            case((is_outgoing, literal("out")), else_=literal("in")).label("direction"),
            other_user.name.label("other_name"),
            other_user.email.label("other_email"),
            my_line.balance_after_paise.label("balance_after"),
        )
        # My own ledger line for this transaction: it carries my running balance after it.
        .join(my_line, (my_line.transaction_id == Transaction.id) & (my_line.wallet_id == wallet_id))
        .join(other_wallet, other_wallet.id == other_wallet_id)
        .outerjoin(other_user, other_user.id == other_wallet.user_id)  # the system wallet has no user
        .where(or_(Transaction.sender_wallet_id == wallet_id, Transaction.receiver_wallet_id == wallet_id))
    )

    if filters.type:
        stmt = stmt.where(Transaction.type == filters.type)
    if filters.direction == "out":
        stmt = stmt.where(Transaction.sender_wallet_id == wallet_id)
    elif filters.direction == "in":
        stmt = stmt.where(Transaction.receiver_wallet_id == wallet_id)
    if filters.date_from:
        stmt = stmt.where(Transaction.created_at >= ist_midnight_utc(filters.date_from))
    if filters.date_to:
        stmt = stmt.where(Transaction.created_at < ist_midnight_utc(filters.date_to + timedelta(days=1)))
    if filters.q:
        pattern = f"%{_escape_like(filters.q)}%"
        stmt = stmt.where(
            or_(
                other_user.name.ilike(pattern, escape="\\"),
                other_user.email.ilike(pattern, escape="\\"),
                Transaction.note.ilike(pattern, escape="\\"),
            )
        )
    return stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc())


def _to_out(row) -> TransactionOut:
    txn: Transaction = row.Transaction
    return TransactionOut(
        id=txn.public_id,
        type=txn.type,
        direction=row.direction,
        amount_paise=txn.amount_paise,
        counterparty=Counterparty(name=row.other_name or SYSTEM_NAME, email=row.other_email),
        note=txn.note,
        status=txn.status,
        created_at=txn.created_at,
        balance_after_paise=row.balance_after,
    )


# ---- keyset pagination: "give me the next 20 older than this one" ----
# Faster than OFFSET on big tables, and rows don't shift between pages when new ones arrive.


def _encode_cursor(public_id: UUID) -> str:
    """The cursor is the public UUID of the last row shown. The internal id is a global counter;
    putting it in the cursor would let anyone estimate how many transactions the platform handles."""
    return str(public_id)


def _decode_cursor(db: Session, wallet_id: int, cursor: str) -> tuple[datetime, int]:
    """Turn the cursor back into (created_at, id) for the keyset query, but only for one of the
    caller's own transactions, so the cursor can't be used to probe other people's rows."""
    invalid = AppError(400, "INVALID_CURSOR", "That page link is invalid. Go back to the first page.")
    try:
        public_id = UUID(cursor)
    except ValueError:
        raise invalid from None
    row = db.execute(
        select(Transaction.created_at, Transaction.id).where(
            Transaction.public_id == public_id,
            or_(Transaction.sender_wallet_id == wallet_id, Transaction.receiver_wallet_id == wallet_id),
        )
    ).first()
    if row is None:
        raise invalid
    return row.created_at, row.id


def list_transactions(
    db: Session, wallet_id: int, filters: Filters, *, limit: int, cursor: str | None
) -> tuple[list[TransactionOut], str | None]:
    stmt = _base_query(wallet_id, filters)
    if cursor:
        after_ts, after_id = _decode_cursor(db, wallet_id, cursor)
        stmt = stmt.where(tuple_(Transaction.created_at, Transaction.id) < tuple_(after_ts, after_id))
    rows = db.execute(stmt.limit(limit + 1)).all()  # one extra row tells us if there's a next page
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = _encode_cursor(rows[-1].Transaction.public_id) if has_more else None
    return [_to_out(r) for r in rows], next_cursor


def get_transaction(db: Session, wallet_id: int, public_id: UUID) -> TransactionOut:
    """404 (not 403) for someone else's transaction, so you can't even learn that it exists."""
    row = db.execute(_base_query(wallet_id, Filters()).where(Transaction.public_id == public_id)).first()
    if row is None:
        raise AppError(404, "TRANSACTION_NOT_FOUND", "We couldn't find that transaction.")
    return _to_out(row)


def get_transaction_by_id(db: Session, wallet_id: int, txn_id: int) -> TransactionOut:
    row = db.execute(_base_query(wallet_id, Filters()).where(Transaction.id == txn_id)).one()
    return _to_out(row)


# ---- CSV export ----

_CSV_HEADER = ["date_ist", "type", "direction", "counterparty", "counterparty_email", "amount_inr", "balance_after_inr", "note", "status", "transaction_id"]


def _csv_safe(value: str | None) -> str:
    """Stop "CSV injection": Excel runs a cell starting with = + - @ as a formula. A leading ' makes it plain text."""
    if value is None:
        return ""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def export_csv(wallet_id: int, filters: Filters, batch_size: int = 500) -> Iterator[str]:
    """Yields the CSV piece by piece, so even a huge history never sits in memory all at once.

    Uses its own DB session because a streamed response keeps running after the route returns.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    def flush() -> str:
        chunk = buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        return chunk

    writer.writerow(_CSV_HEADER)
    yield flush()
    with get_sessionmaker()() as db:
        cursor: tuple[datetime, int] | None = None
        while True:
            stmt = _base_query(wallet_id, filters)
            if cursor:
                stmt = stmt.where(tuple_(Transaction.created_at, Transaction.id) < tuple_(*cursor))
            rows = db.execute(stmt.limit(batch_size)).all()
            for row in rows:
                t = _to_out(row)
                signed = t.amount_paise if t.direction == "in" else -t.amount_paise
                writer.writerow(
                    [
                        t.created_at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                        t.type,
                        t.direction,
                        _csv_safe(t.counterparty.name),
                        _csv_safe(t.counterparty.email),
                        paise_to_rupees(signed),
                        paise_to_rupees(t.balance_after_paise),
                        _csv_safe(t.note),
                        t.status,
                        str(t.id),
                    ]
                )
            if rows:
                yield flush()
            if len(rows) < batch_size:
                return
            last = rows[-1].Transaction
            cursor = (last.created_at, last.id)


# ---- dashboard chart: money in / out per day ----

_SUMMARY_SQL = text(
    """
    WITH days AS (
        SELECT d::date AS day
        FROM generate_series(CAST(:start_day AS date), CAST(:end_day AS date), interval '1 day') AS d
    )
    SELECT days.day,
           -- SUM(bigint) is NUMERIC in Postgres; cast back to bigint so Python gets an int, not a Decimal.
           COALESCE(SUM(le.amount_paise) FILTER (WHERE le.amount_paise > 0), 0)::bigint  AS money_in,
           COALESCE(-SUM(le.amount_paise) FILTER (WHERE le.amount_paise < 0), 0)::bigint AS money_out
    FROM days
    LEFT JOIN ledger_entries le
           ON le.wallet_id = :wallet_id
          AND le.created_at >= :start_ts
          AND (le.created_at AT TIME ZONE 'Asia/Kolkata')::date = days.day
    GROUP BY days.day
    ORDER BY days.day
    """
)


def daily_summary(db: Session, wallet_id: int, days: int) -> list[SummaryDay]:
    end_day = datetime.now(IST).date()
    start_day = end_day - timedelta(days=days - 1)
    rows = db.execute(
        _SUMMARY_SQL,
        {"wallet_id": wallet_id, "start_day": start_day, "end_day": end_day, "start_ts": ist_midnight_utc(start_day)},
    ).all()
    return [SummaryDay(date=r.day, money_in_paise=r.money_in, money_out_paise=r.money_out) for r in rows]

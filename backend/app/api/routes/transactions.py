from datetime import date

_EARLIEST, _LATEST = date(2000, 1, 1), date(2100, 12, 31)
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.core.db import get_db
from app.core.errors import AppError
from app.core.money import today_ist
from app.schemas.wallet import TransactionOut, TransactionPage
from app.services import transactions_service, wallet_service
from app.services.transactions_service import Filters

router = APIRouter(prefix="/transactions", tags=["transactions"])


def filters_from_query(
    q: Annotated[str | None, Query(max_length=100)] = None,
    type: Literal["topup", "transfer"] | None = None,
    direction: Literal["in", "out"] | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
) -> Filters:
    # Extreme dates (0001-01-01, 9999-12-31) overflow when shifted to IST midnight in UTC, so keep a sane range.
    for d in (date_from, date_to):
        if d is not None and not (_EARLIEST <= d <= _LATEST):
            raise AppError(422, "INVALID_DATE_RANGE", "Pick dates between 2000 and 2100.")
    if date_from and date_to and date_from > date_to:
        raise AppError(422, "INVALID_DATE_RANGE", "The start date must be on or before the end date.")
    return Filters(q=(q or "").strip() or None, type=type, direction=direction, date_from=date_from, date_to=date_to)


@router.get("", response_model=TransactionPage)
def list_my_transactions(
    filters: Filters = Depends(filters_from_query),
    cursor: str | None = Query(None, max_length=200),
    limit: int = Query(20, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionPage:
    wallet = wallet_service.wallet_for_user(db, user.id)  # always the caller's own wallet (Rule 8)
    items, next_cursor = transactions_service.list_transactions(db, wallet.id, filters, limit=limit, cursor=cursor)
    return TransactionPage(items=items, next_cursor=next_cursor)


# Declared before "/{public_id}" so "export.csv" isn't mistaken for an id.
@router.get("/export.csv")
def export_my_transactions(
    filters: Filters = Depends(filters_from_query),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    wallet = wallet_service.wallet_for_user(db, user.id)
    filename = f"paisaflow-transactions-{today_ist().isoformat()}.csv"
    return StreamingResponse(
        transactions_service.export_csv(wallet.id, filters),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{public_id}", response_model=TransactionOut)
def get_my_transaction(
    public_id: UUID, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> TransactionOut:
    wallet = wallet_service.wallet_for_user(db, user.id)
    return transactions_service.get_transaction(db, wallet.id, public_id)

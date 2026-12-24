from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.api.money_deps import IdempotencyKey, money_response
from app.core.config import get_settings
from app.core.db import get_db
from app.schemas.wallet import SummaryOut, TopupRequest, TransactionOut, WalletOut
from app.services import transactions_service, wallet_service

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.get("", response_model=WalletOut)
def get_my_wallet(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)) -> WalletOut:
    wallet = wallet_service.wallet_for_user(db, user.id)
    return WalletOut(
        balance_paise=wallet.balance_paise,
        topup_daily_limit_paise=get_settings().topup_daily_limit_paise,
        topped_up_today_paise=wallet_service.topped_up_today(db, user.id),
    )


@router.get("/summary", response_model=SummaryOut)
def get_summary(
    days: int = Query(30, ge=7, le=90),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SummaryOut:
    wallet = wallet_service.wallet_for_user(db, user.id)
    return SummaryOut(days=transactions_service.daily_summary(db, wallet.id, days))


@router.post("/topup", response_model=TransactionOut, status_code=201)
def add_demo_money(
    body: TopupRequest,
    idempotency_key: IdempotencyKey,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionOut:
    result = wallet_service.topup(db, user_id=user.id, amount_paise=body.amount_paise, idempotency_key=idempotency_key)
    wallet = wallet_service.wallet_for_user(db, user.id)
    return money_response(response, result, transactions_service.get_transaction_by_id(db, wallet.id, result.transaction.id))

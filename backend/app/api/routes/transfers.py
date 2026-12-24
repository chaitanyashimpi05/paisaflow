from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.api.money_deps import IdempotencyKey, money_response
from app.core.config import get_settings
from app.core.db import get_db
from app.schemas.wallet import RecipientOut, TransactionOut, TransferPreviewRequest, TransferRequest
from app.services import rate_limit, transactions_service, wallet_service

router = APIRouter(prefix="/transfers", tags=["transfers"])


def _short_name(full_name: str) -> str:
    """'Asha Rao' -> 'Asha R.' Enough to confirm you picked the right person, without exposing the full name."""
    parts = full_name.split()
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."


@router.post("/preview", response_model=RecipientOut)
def preview_transfer(
    body: TransferPreviewRequest, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> RecipientOut:
    """The 'review' step: confirm who you're paying before you press Send. Moves no money."""
    rate_limit.hit("transfer_preview", rate_limit.rate_key(str(user.id)), get_settings().preview_limit_per_user, 60)
    recipient, _ = wallet_service.find_recipient(db, sender_user_id=user.id, to_email=body.to_email)
    return RecipientOut(display_name=_short_name(recipient.name), email=recipient.email)


@router.post("", response_model=TransactionOut, status_code=201)
def send_money(
    body: TransferRequest,
    idempotency_key: IdempotencyKey,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionOut:
    # Counted before anything else (and committed on its own), so failed attempts count too:
    # without this, POST /transfers would be an unlimited "does this email have an account?" oracle.
    rate_limit.hit("transfer", rate_limit.rate_key(str(user.id)), get_settings().transfer_limit_per_user, 60)
    result = wallet_service.transfer(
        db,
        user_id=user.id,
        to_email=body.to_email,
        amount_paise=body.amount_paise,
        note=body.note,
        idempotency_key=idempotency_key,
    )
    wallet = wallet_service.wallet_for_user(db, user.id)
    return money_response(response, result, transactions_service.get_transaction_by_id(db, wallet.id, result.transaction.id))

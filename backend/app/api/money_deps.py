"""Shared bits for the money routes."""

from typing import Annotated

from fastapi import Header, Response, status

from app.schemas.wallet import TransactionOut
from app.services.wallet_service import MoneyResult

# The frontend generates one random UUID per "Send" click and reuses it on retries.
IdempotencyKey = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_\-]+$"),
]


def money_response(response: Response, result: MoneyResult, out: TransactionOut) -> TransactionOut:
    """201 for a new payment. 200 + Idempotent-Replayed for a retry that returned the original."""
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    else:
        response.status_code = status.HTTP_201_CREATED
    return out

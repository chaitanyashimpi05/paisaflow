"""Request/response shapes for wallet, transfers and history.

Amounts are STRICT integers of paise: JSON 1.5, 5.0, "5" and true are all rejected with 422.
(Postgres would silently round 1.5 into a BIGINT, so the API boundary must stop it.)
"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.core.config import get_settings

_settings = get_settings()

TopupAmount = Annotated[int, Field(strict=True, gt=0, le=_settings.max_topup_paise)]
TransferAmount = Annotated[int, Field(strict=True, gt=0, le=_settings.max_transfer_paise)]
Note = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140, pattern=r"^[^\x00-\x1f\x7f]+$")
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _HasEmail(_Strict):
    to_email: EmailStr

    @field_validator("to_email")
    @classmethod
    def lowercase(cls, v: str) -> str:
        return v.lower()


class TopupRequest(_Strict):
    amount_paise: TopupAmount


class TransferPreviewRequest(_HasEmail):
    amount_paise: TransferAmount | None = None


class TransferRequest(_HasEmail):
    amount_paise: TransferAmount
    note: Note | None = None


class WalletOut(BaseModel):
    balance_paise: int
    currency: Literal["INR"] = "INR"
    topup_daily_limit_paise: int
    topped_up_today_paise: int
    is_demo_money: Literal[True] = True


class RecipientOut(BaseModel):
    display_name: str  # "Asha R." - enough to confirm, not the full name
    email: str


class Counterparty(BaseModel):
    name: str
    email: str | None  # None for the system wallet ("PaisaFlow demo money")


class TransactionOut(BaseModel):
    id: UUID
    type: Literal["topup", "transfer"]
    direction: Literal["in", "out"]
    amount_paise: int
    counterparty: Counterparty
    note: str | None
    status: str
    created_at: datetime
    balance_after_paise: int  # YOUR balance right after this transaction (the passbook column)


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    next_cursor: str | None


class SummaryDay(BaseModel):
    date: date
    money_in_paise: int
    money_out_paise: int


class SummaryOut(BaseModel):
    days: list[SummaryDay]

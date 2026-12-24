"""Response shapes for the admin pages."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Person(BaseModel):
    name: str
    email: str


class AlertTransaction(BaseModel):
    id: UUID  # the public id, same as users see
    amount_paise: int
    note: str | None
    created_at: datetime
    sender: Person
    receiver: Person


class FraudAlertOut(BaseModel):
    id: int
    reason: Literal["velocity", "large_amount", "large_new_receiver"]
    status: Literal["open", "reviewed"]
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: Person | None
    transaction: AlertTransaction


class FraudAlertPage(BaseModel):
    items: list[FraudAlertOut]
    next_cursor: str | None


class ReviewAlertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Only one transition exists: open -> reviewed. Re-opening is deliberately not offered.
    status: Literal["reviewed"]


class StatsOut(BaseModel):
    users: int
    transactions: int
    open_alerts: int
    total_user_balance_paise: int
    system_wallet_balance_paise: int  # negative: all demo money ever issued
    ledger_sum_paise: int  # must always be 0
    wallets_out_of_sync: int  # wallets whose balance differs from the sum of their ledger lines; must be 0
    books_balanced: bool

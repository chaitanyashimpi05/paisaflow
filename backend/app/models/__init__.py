"""Importing this package registers every table on Base.metadata (Alembic needs that)."""

from app.models.base import Base
from app.models.fraud_alert import FraudAlert
from app.models.ledger_entry import LedgerEntry
from app.models.rate_limit import RateLimitBucket
from app.models.session import UserSession
from app.models.transaction import Transaction
from app.models.user import User
from app.models.wallet import Wallet

__all__ = [
    "Base",
    "FraudAlert",
    "LedgerEntry",
    "RateLimitBucket",
    "Transaction",
    "User",
    "UserSession",
    "Wallet",
]

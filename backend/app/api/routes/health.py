import logging

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.models import Wallet

router = APIRouter(tags=["health"])
logger = logging.getLogger("paisaflow.health")


@router.get("/health")
def liveness() -> dict[str, str]:
    """Is the process up? Doesn't touch the database, so a DB outage won't make the platform restart the app."""
    return {"status": "ok"}


@router.get("/health/ready")
def readiness(db: Session = Depends(get_db)) -> dict[str, str]:
    """Can we serve traffic? Checks the DB is reachable and migrated (the system wallet exists)."""
    try:
        db.execute(text("SELECT 1"))
        has_system_wallet = db.scalar(select(Wallet.id).where(Wallet.is_system)) is not None
    except SQLAlchemyError:
        logger.exception("readiness check failed")
        raise AppError(503, "DB_UNAVAILABLE", "The database is not reachable.") from None
    if not has_system_wallet:
        raise AppError(503, "NOT_MIGRATED", "The database has not been migrated. Run: alembic upgrade head")
    return {"status": "ready"}

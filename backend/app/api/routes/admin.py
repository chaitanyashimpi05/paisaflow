from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.core.db import get_db
from app.schemas.admin import FraudAlertOut, FraudAlertPage, ReviewAlertRequest, StatsOut
from app.services import admin_service

# require_admin on the router itself: no admin endpoint can be added by mistake without the check.
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/fraud-alerts", response_model=FraudAlertPage)
def list_fraud_alerts(
    status: Literal["open", "reviewed"] | None = None,
    cursor: str | None = Query(None, max_length=30),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> FraudAlertPage:
    items, next_cursor = admin_service.list_alerts(db, status=status, limit=limit, cursor=cursor)
    return FraudAlertPage(items=items, next_cursor=next_cursor)


@router.patch("/fraud-alerts/{alert_id}", response_model=FraudAlertOut)
def review_fraud_alert(
    body: ReviewAlertRequest,  # noqa: ARG001 - only "reviewed" is accepted; validated by the schema
    alert_id: int = Path(ge=1, le=2**63 - 1),
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
) -> FraudAlertOut:
    return admin_service.review_alert(db, alert_id=alert_id, admin_id=admin.id)


@router.get("/stats", response_model=StatsOut)
def system_stats(db: Session = Depends(get_db)) -> StatsOut:
    return admin_service.stats(db)

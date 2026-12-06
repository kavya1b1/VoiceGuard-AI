"""Analytics and tenant-wide immutable audit-log endpoints."""

from datetime import datetime
import math

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, enforce_rate_limit, get_current_principal
from app.core.database import get_db
from app.core.exceptions import ValidationError
from app.core.sql import LIKE_ESCAPE, escape_like
from app.models import AuditEvent
from app.schemas.analytics import AnalyticsOverviewResponse, AnalyticsViolationsResponse
from app.schemas.audit import AuditEventResponse, PaginatedAuditEventsResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(tags=["Analytics & Audit Logs"], dependencies=[Depends(enforce_rate_limit)])


@router.get("/analytics/overview", response_model=AnalyticsOverviewResponse)
def analytics_overview(
    date_from: datetime | None = Query(default=None, description="Window start (default: now - 30 days)"),
    date_to: datetime | None = Query(default=None, description="Window end (default: now); max span 366 days"),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> AnalyticsOverviewResponse:
    try:
        return AnalyticsService.get_overview(db, principal.tenant_id, date_from, date_to)
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/analytics/violations", response_model=AnalyticsViolationsResponse)
def analytics_violations(
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1, description="Page of policy_performance"),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> AnalyticsViolationsResponse:
    try:
        return AnalyticsService.get_violations_analytics(
            db, principal.tenant_id, date_from, date_to, page, page_size
        )
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get("/audit-logs", response_model=PaginatedAuditEventsResponse)
def list_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    event_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=200),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> PaginatedAuditEventsResponse:
    stmt = select(AuditEvent).where(AuditEvent.tenant_id == principal.tenant_id)
    count_stmt = select(func.count(AuditEvent.id)).where(AuditEvent.tenant_id == principal.tenant_id)

    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
        count_stmt = count_stmt.where(AuditEvent.event_type == event_type)
    if status_filter:
        stmt = stmt.where(AuditEvent.status == status_filter)
        count_stmt = count_stmt.where(AuditEvent.status == status_filter)
    if date_from:
        stmt = stmt.where(AuditEvent.created_at >= date_from)
        count_stmt = count_stmt.where(AuditEvent.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditEvent.created_at <= date_to)
        count_stmt = count_stmt.where(AuditEvent.created_at <= date_to)
    if search:
        pat = f"%{escape_like(search.strip())}%"
        cond = (
            AuditEvent.event_type.ilike(pat, escape=LIKE_ESCAPE)
            | AuditEvent.policy_version_bundle.ilike(pat, escape=LIKE_ESCAPE)
            | AuditEvent.error_message.ilike(pat, escape=LIKE_ESCAPE)
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int(db.scalar(count_stmt) or 0)
    offset = (page - 1) * page_size
    events = list(
        db.scalars(stmt.order_by(AuditEvent.created_at.desc()).offset(offset).limit(page_size)).all()
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedAuditEventsResponse(
        items=[AuditEventResponse.model_validate(e) for e in events],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )

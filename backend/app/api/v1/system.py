"""System health, queue telemetry, and public runtime-config endpoints.

`/system/health` is unauthenticated (load balancers / Docker healthchecks) and therefore returns
only sanitized, fixed-vocabulary details - never raw exception text, connection strings or
hostnames. `/system/metrics` is tenant-scoped and uses database-side aggregation only.
"""

from datetime import datetime, timedelta, timezone
import time

from fastapi import APIRouter, Depends, Query
import redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, enforce_rate_limit, get_current_principal
from app.core.config import get_settings
from app.core.database import get_db
from app.models import AuditJob, ProcessingMetric
from app.models.enums import JobStatus
from app.schemas.system import (
    ComponentStatus,
    PublicConfigResponse,
    SystemHealthResponse,
    SystemMetricsResponse,
)

router = APIRouter(prefix="/system", tags=["System"], dependencies=[Depends(enforce_rate_limit)])

_DEMO_EVALUATOR_LABEL = "demo-heuristic-evaluator (NOT a production-grade model)"


@router.get("/public-config", response_model=PublicConfigResponse)
def public_config() -> PublicConfigResponse:
    """Non-sensitive runtime flags the login screen needs (e.g. whether demo mode is active)."""
    settings = get_settings()
    return PublicConfigResponse(
        environment=settings.app_env,
        demo_mode=(not settings.is_production)
        or settings.ai_provider == "demo"
        or settings.stt_is_simulated,
        show_demo_credentials=not settings.is_production,
        ai_provider=settings.ai_provider,
        stt_simulated=settings.stt_is_simulated,
    )


@router.get("/health", response_model=SystemHealthResponse)
def system_health(db: Session = Depends(get_db)) -> SystemHealthResponse:
    settings = get_settings()
    components: list[ComponentStatus] = []

    components.append(ComponentStatus(name="api", status="healthy", latency_ms=0.1, details="API active"))

    t0 = time.perf_counter()
    db_status = "healthy"
    db_details = "Connected"
    queue_depth = 0
    try:
        db.execute(text("SELECT 1"))
        queue_depth = int(
            db.scalar(
                select(func.count(AuditJob.id)).where(
                    AuditJob.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value])
                )
            )
            or 0
        )
    except Exception:
        db_status = "unavailable"
        db_details = "Database unavailable"
    components.append(
        ComponentStatus(
            name="database", status=db_status, latency_ms=round((time.perf_counter() - t0) * 1000.0, 2), details=db_details
        )
    )

    t1 = time.perf_counter()
    redis_status = "healthy"
    redis_details = "PONG"
    try:
        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1.5, socket_timeout=1.5)
        r.ping()
    except Exception as exc:
        redis_status = "degraded" if (settings.celery_task_always_eager and not settings.is_production) else "unavailable"
        redis_details = f"Unavailable ({exc.__class__.__name__})"
    components.append(
        ComponentStatus(
            name="redis", status=redis_status, latency_ms=round((time.perf_counter() - t1) * 1000.0, 2), details=redis_details
        )
    )

    active_workers = 0
    worker_status = "degraded"
    worker_details = "No active Celery workers inspected"
    if settings.celery_task_always_eager:
        worker_status = "healthy"
        worker_details = "Eager inline mode active"
    elif redis_status == "healthy":
        try:
            from app.workers.celery_app import celery_app

            ping_res = celery_app.control.inspect(timeout=1.0).ping() or {}
            active_workers = len(ping_res)
            if active_workers > 0:
                worker_status = "healthy"
                worker_details = f"{active_workers} worker(s) online"
        except Exception:
            worker_details = "Worker inspection failed"
    components.append(ComponentStatus(name="workers", status=worker_status, details=worker_details))

    overall = "healthy"
    if db_status == "unavailable":
        overall = "unavailable"
    elif any(c.status != "healthy" for c in components):
        overall = "degraded"

    return SystemHealthResponse(
        status=overall,
        version="1.1.0",
        environment=settings.app_env,
        components=components,
        queue_depth=queue_depth,
        active_workers=active_workers,
        ai_provider=settings.ai_provider,
        whisper_provider=settings.whisper_provider,
        stt_simulated=settings.stt_is_simulated,
        evaluator_is_demo=settings.ai_provider == "demo",
    )


@router.get("/metrics", response_model=SystemMetricsResponse)
def system_metrics(
    window_hours: int = Query(default=24, ge=1, le=24 * 31, description="Window for latency/throughput figures"),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> SystemMetricsResponse:
    settings = get_settings()
    tenant = principal.tenant_id

    # Job counts: one GROUP BY served by ix_audit_jobs_tenant_status (no row loading).
    by_status = dict(
        db.execute(
            select(AuditJob.status, func.count(AuditJob.id))
            .where(AuditJob.tenant_id == tenant)
            .group_by(AuditJob.status)
        ).all()
    )
    total_jobs = int(sum(by_status.values()))

    now = datetime.now(timezone.utc)
    window_start = now - timedelta(hours=window_hours)
    avg_total, avg_policy, avg_ai, avg_ver = db.execute(
        select(
            func.avg(ProcessingMetric.total_duration_ms),
            func.avg(ProcessingMetric.policy_engine_ms),
            func.avg(ProcessingMetric.ai_evaluator_ms),
            func.avg(ProcessingMetric.verification_ms),
        ).where(ProcessingMetric.tenant_id == tenant, ProcessingMetric.recorded_at >= window_start)
    ).one()
    recent_completed = int(
        db.scalar(
            select(func.count(ProcessingMetric.id)).where(
                ProcessingMetric.tenant_id == tenant,
                ProcessingMetric.recorded_at >= now - timedelta(minutes=1),
            )
        )
        or 0
    )

    return SystemMetricsResponse(
        total_jobs=total_jobs,
        queued_jobs=int(by_status.get(JobStatus.QUEUED.value, 0)),
        running_jobs=int(by_status.get(JobStatus.RUNNING.value, 0)),
        completed_jobs=int(by_status.get(JobStatus.COMPLETED.value, 0)),
        failed_jobs=int(by_status.get(JobStatus.FAILED.value, 0)),
        dead_letter_jobs=int(by_status.get(JobStatus.DEAD_LETTER.value, 0)),
        avg_total_ms=round(float(avg_total or 0.0), 2),
        avg_policy_ms=round(float(avg_policy or 0.0), 2),
        avg_ai_ms=round(float(avg_ai or 0.0), 2),
        avg_verification_ms=round(float(avg_ver or 0.0), 2),
        throughput_per_minute=float(recent_completed),
        window_hours=window_hours,
        provider_status={
            "ai_provider": settings.ai_provider,
            "llm_model": settings.llm_model if settings.ai_provider == "openai_compatible" else _DEMO_EVALUATOR_LABEL,
            "whisper_provider": settings.whisper_provider,
            "stt_simulated": str(settings.stt_is_simulated).lower(),
        },
    )

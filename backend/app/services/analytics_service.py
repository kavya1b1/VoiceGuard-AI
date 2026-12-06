"""Tenant-scoped analytics computed ENTIRELY with database-side aggregation.

Nothing here loads conversations, findings, metrics or jobs into application memory: every
figure is a COUNT/SUM/AVG/GROUP BY (or a single-row OFFSET lookup for percentiles) executed by
the database, filtered by tenant and a bounded date window, and served by composite indexes
(see models/entities.py). Result sets are bounded by construction (<=366 daily points, a fixed
number of severities/categories/buckets, and paginated policy rows).

Percentiles use the nearest-rank method on both SQLite and PostgreSQL: one COUNT, then one
`ORDER BY ... LIMIT 1 OFFSET k` per percentile.
"""

from datetime import date, datetime, timedelta, timezone
import math
from uuid import UUID

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationError
from app.models import AuditFinding, Conversation, Policy, ProcessingMetric
from app.models.enums import AuditStatus, ComplianceOutcome, Severity, VerificationStatus
from app.schemas.analytics import (
    AnalyticsOverviewResponse,
    AnalyticsViolationsResponse,
    CategoryBreakdownItem,
    DailyTrendPoint,
    PolicyAnalyticsItem,
    RiskBucketItem,
    SeverityBreakdownItem,
)

DEFAULT_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 366

_COMPLETED = AuditStatus.COMPLETED.value
_FAILED = AuditStatus.FAILED.value


def resolve_window(
    date_from: datetime | None, date_to: datetime | None
) -> tuple[datetime, datetime]:
    """Normalise a requested window to tz-aware UTC and enforce the maximum span."""
    end = date_to or datetime.now(timezone.utc)
    start = date_from or (end - timedelta(days=DEFAULT_WINDOW_DAYS))
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if start > end:
        raise ValidationError("date_from must not be after date_to.")
    if end - start > timedelta(days=MAX_WINDOW_DAYS):
        raise ValidationError(f"Analytics window may not exceed {MAX_WINDOW_DAYS} days.")
    return start, end


def _count_if(condition):  # SUM(CASE WHEN cond THEN 1 ELSE 0 END), portable and NULL-safe
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def _day_expr(db: Session, column):
    if db.get_bind().dialect.name == "postgresql":
        return cast(func.timezone("UTC", column), Date)
    return func.date(column)


def _percentile(db: Session, tenant_id: UUID, start: datetime, end: datetime, q: float) -> float:
    base = (
        ProcessingMetric.tenant_id == tenant_id,
        ProcessingMetric.recorded_at >= start,
        ProcessingMetric.recorded_at <= end,
    )
    n = int(db.scalar(select(func.count(ProcessingMetric.id)).where(*base)) or 0)
    if n == 0:
        return 0.0
    k = min(n - 1, max(0, math.ceil(q * n) - 1))
    value = db.scalar(
        select(ProcessingMetric.total_duration_ms)
        .where(*base)
        .order_by(ProcessingMetric.total_duration_ms.asc())
        .offset(k)
        .limit(1)
    )
    return round(float(value or 0.0), 2)


def latency_summary(db: Session, tenant_id: UUID, start: datetime, end: datetime) -> dict[str, float]:
    avg_, max_ = db.execute(
        select(func.avg(ProcessingMetric.total_duration_ms), func.max(ProcessingMetric.total_duration_ms)).where(
            ProcessingMetric.tenant_id == tenant_id,
            ProcessingMetric.recorded_at >= start,
            ProcessingMetric.recorded_at <= end,
        )
    ).one()
    return {
        "avg": round(float(avg_ or 0.0), 2),
        "p50": _percentile(db, tenant_id, start, end, 0.50),
        "p95": _percentile(db, tenant_id, start, end, 0.95),
        "p99": _percentile(db, tenant_id, start, end, 0.99),
        "max": round(float(max_ or 0.0), 2),
    }


def _conv_window(tenant_id: UUID, start: datetime, end: datetime):
    return (
        Conversation.tenant_id == tenant_id,
        Conversation.created_at >= start,
        Conversation.created_at <= end,
    )


def _findings_in_window(tenant_id: UUID, start: datetime, end: datetime):
    """Filter findings to the conversation cohort with a SEMI-JOIN (`conversation_id IN (...)`).

    Do NOT rewrite this as `JOIN conversations`: measured on SQLite with 20,000 conversations the
    join form let the planner probe the tenant-wide findings index once per conversation
    (~28.6 s) while this form takes ~60 ms. The semi-join states the intent and keeps the plan
    stable regardless of join-order heuristics (tests/regression/test_analytics_scalability.py
    guards the latency).
    """
    cohort = select(Conversation.id).where(*_conv_window(tenant_id, start, end))
    return (AuditFinding.tenant_id == tenant_id, AuditFinding.conversation_id.in_(cohort))


class AnalyticsService:
    """Computes non-fabricated, database-backed compliance and latency analytics."""

    @staticmethod
    def get_overview(
        db: Session,
        tenant_id: UUID,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> AnalyticsOverviewResponse:
        start, end = resolve_window(date_from, date_to)
        window = _conv_window(tenant_id, start, end)

        completed_c = Conversation.audit_status == _COMPLETED
        totals = db.execute(
            select(
                func.count(Conversation.id),
                _count_if(completed_c),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.COMPLIANT.value)),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.FLAGGED.value)),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value)),
                _count_if(Conversation.compliance_outcome == ComplianceOutcome.INDETERMINATE.value),
                _count_if(Conversation.audit_status == _FAILED),
                func.avg(case((completed_c, Conversation.risk_score))),
            ).where(*window)
        ).one()
        total, completed, compliant, flagged, review_required, indeterminate, failures, avg_risk = totals
        total, completed, compliant = int(total), int(completed), int(compliant)
        flagged, review_required = int(flagged), int(review_required)
        indeterminate, failures = int(indeterminate), int(failures)

        # Explicit definition: the rate's denominator is ALL completed audits, including those
        # that need review, so unresolved findings can never inflate the compliance rate.
        compliance_rate = round((compliant / completed) * 100.0, 2) if completed > 0 else 0.0

        day = _day_expr(db, Conversation.created_at).label("day")
        daily_rows = db.execute(
            select(
                day,
                func.count(Conversation.id),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.COMPLIANT.value)),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.FLAGGED.value)),
                _count_if(completed_c & (Conversation.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value)),
                _count_if(Conversation.audit_status == _FAILED),
            )
            .where(*window)
            .group_by(day)
            .order_by(day)
        ).all()
        daily_trends = [
            DailyTrendPoint(
                date=d.isoformat() if isinstance(d, date) else str(d),
                total=int(t),
                compliant=int(c),
                flagged=int(f),
                review_required=int(r),
                failed=int(x),
            )
            for d, t, c, f, r, x in daily_rows
        ]

        finding_rows = db.execute(
            select(
                AuditFinding.severity,
                AuditFinding.category,
                AuditFinding.verification_status,
                func.count(AuditFinding.id),
            )
            .where(*_findings_in_window(tenant_id, start, end))
            .group_by(AuditFinding.severity, AuditFinding.category, AuditFinding.verification_status)
        ).all()

        sev_counts: dict[str, int] = {s.value: 0 for s in Severity}
        cat_total: dict[str, int] = {}
        cat_verified: dict[str, int] = {}
        for sev, cat, ver, cnt in finding_rows:
            cat_total[cat] = cat_total.get(cat, 0) + int(cnt)
            if ver == VerificationStatus.VERIFIED.value:
                sev_counts[sev] = sev_counts.get(sev, 0) + int(cnt)
                cat_verified[cat] = cat_verified.get(cat, 0) + int(cnt)
        critical_violations = sev_counts.get(Severity.CRITICAL.value, 0)

        lat = latency_summary(db, tenant_id, start, end)

        return AnalyticsOverviewResponse(
            total_conversations=total,
            completed_conversations=completed,
            compliant_conversations=compliant,
            flagged_conversations=flagged,
            review_required_conversations=review_required,
            indeterminate_conversations=indeterminate,
            critical_violations=critical_violations,
            processing_failures=failures,
            pending_or_incomplete=total - completed - failures,
            compliance_rate_pct=compliance_rate,
            avg_risk_score=round(float(avg_risk or 0.0), 2),
            avg_latency_ms=lat["avg"],
            p95_latency_ms=lat["p95"],
            p99_latency_ms=lat["p99"],
            daily_trends=daily_trends,
            severity_distribution=[
                SeverityBreakdownItem(severity=s, count=cnt) for s, cnt in sev_counts.items()
            ],
            category_distribution=[
                CategoryBreakdownItem(
                    category=cat, count=cat_total[cat], verified_count=cat_verified.get(cat, 0)
                )
                for cat in sorted(cat_total, key=lambda c: (-cat_verified.get(c, 0), -cat_total[c], c))
            ],
            window_start=start,
            window_end=end,
        )

    @staticmethod
    def get_violations_analytics(
        db: Session,
        tenant_id: UUID,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> AnalyticsViolationsResponse:
        start, end = resolve_window(date_from, date_to)
        window = _conv_window(tenant_id, start, end)
        verified = AuditFinding.verification_status == VerificationStatus.VERIFIED.value
        rejected = AuditFinding.verification_status == VerificationStatus.REJECTED.value

        cat_rows = db.execute(
            select(AuditFinding.category, func.count(AuditFinding.id), _count_if(verified))
            .where(*_findings_in_window(tenant_id, start, end))
            .group_by(AuditFinding.category)
            .order_by(func.count(AuditFinding.id).desc(), AuditFinding.category.asc())
        ).all()
        category_distribution = [
            CategoryBreakdownItem(category=c, count=int(t), verified_count=int(v)) for c, t, v in cat_rows
        ]

        # Per-policy performance: aggregate findings per policy_code in SQL, then page the
        # tenant's policy list (outer join keeps policies that never triggered).
        agg = (
            select(
                AuditFinding.policy_code.label("policy_code"),
                func.count(AuditFinding.id).label("total"),
                _count_if(verified).label("verified"),
                _count_if(rejected).label("rejected"),
            )
            .where(*_findings_in_window(tenant_id, start, end))
            .group_by(AuditFinding.policy_code)
            .subquery()
        )
        policy_total = int(
            db.scalar(select(func.count(Policy.id)).where(Policy.tenant_id == tenant_id)) or 0
        )
        policy_rows = db.execute(
            select(
                Policy.code,
                Policy.name,
                Policy.category,
                Policy.severity,
                func.coalesce(agg.c.total, 0),
                func.coalesce(agg.c.verified, 0),
                func.coalesce(agg.c.rejected, 0),
            )
            .outerjoin(agg, agg.c.policy_code == Policy.code)
            .where(Policy.tenant_id == tenant_id)
            .order_by(Policy.code.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        policy_perf = [
            PolicyAnalyticsItem(
                policy_code=code,
                policy_name=name,
                category=cat,
                severity=sev,
                total_triggers=int(t),
                verified_triggers=int(v),
                rejected_triggers=int(r),
            )
            for code, name, cat, sev, t, v, r in policy_rows
        ]

        completed_c = Conversation.audit_status == _COMPLETED
        rs = Conversation.risk_score
        b = db.execute(
            select(
                _count_if(completed_c & (rs <= 20)),
                _count_if(completed_c & (rs > 20) & (rs <= 40)),
                _count_if(completed_c & (rs > 40) & (rs <= 60)),
                _count_if(completed_c & (rs > 60) & (rs <= 80)),
                _count_if(completed_c & (rs > 80)),
                _count_if(Conversation.audit_status == _FAILED),
                _count_if(Conversation.compliance_outcome == ComplianceOutcome.INDETERMINATE.value),
                _count_if(Conversation.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value),
            ).where(*window)
        ).one()
        labels = ["0-20", "21-40", "41-60", "61-80", "81-100"]

        lat = latency_summary(db, tenant_id, start, end)
        return AnalyticsViolationsResponse(
            category_distribution=category_distribution,
            policy_performance=policy_perf,
            policy_performance_total=policy_total,
            page=page,
            page_size=page_size,
            risk_distribution=[RiskBucketItem(bucket=l, count=int(c)) for l, c in zip(labels, b[:5])],
            failure_count=int(b[5]),
            indeterminate_count=int(b[6]),
            review_required_count=int(b[7]),
            latency_percentiles={k: lat[k] for k in ("p50", "p95", "p99", "max")},
            window_start=start,
            window_end=end,
        )

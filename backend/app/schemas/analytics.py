"""Analytics response schemas."""

from datetime import datetime

from pydantic import BaseModel


class DailyTrendPoint(BaseModel):
    date: str
    total: int
    compliant: int
    flagged: int
    failed: int
    review_required: int = 0


class CategoryBreakdownItem(BaseModel):
    category: str
    count: int
    verified_count: int


class SeverityBreakdownItem(BaseModel):
    severity: str
    count: int


class PolicyAnalyticsItem(BaseModel):
    policy_code: str
    policy_name: str
    category: str
    severity: str
    total_triggers: int
    verified_triggers: int
    rejected_triggers: int


class RiskBucketItem(BaseModel):
    bucket: str
    count: int


class AnalyticsOverviewResponse(BaseModel):
    total_conversations: int
    completed_conversations: int
    compliant_conversations: int
    flagged_conversations: int
    review_required_conversations: int = 0
    indeterminate_conversations: int = 0
    critical_violations: int
    processing_failures: int
    pending_or_incomplete: int
    compliance_rate_pct: float
    avg_risk_score: float
    avg_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    daily_trends: list[DailyTrendPoint]
    severity_distribution: list[SeverityBreakdownItem]
    category_distribution: list[CategoryBreakdownItem]
    window_start: datetime | None = None
    window_end: datetime | None = None


class AnalyticsViolationsResponse(BaseModel):
    category_distribution: list[CategoryBreakdownItem]
    policy_performance: list[PolicyAnalyticsItem]
    policy_performance_total: int = 0
    page: int = 1
    page_size: int = 25
    risk_distribution: list[RiskBucketItem]
    failure_count: int
    indeterminate_count: int
    review_required_count: int = 0
    latency_percentiles: dict[str, float]
    window_start: datetime | None = None
    window_end: datetime | None = None

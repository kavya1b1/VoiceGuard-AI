"""Prometheus monitoring and metrics instrumentation."""

from prometheus_client import Counter, Gauge, Histogram, generate_latest

CONVERSATIONS_INGESTED = Counter(
    "voiceguard_conversations_ingested_total",
    "Total conversations ingested",
    ["source"],
)

AUDITS_COMPLETED = Counter(
    "voiceguard_audits_completed_total",
    "Total audit jobs finalized",
    ["audit_status", "compliance_outcome"],
)

VIOLATIONS_DETECTED = Counter(
    "voiceguard_violations_detected_total",
    "Total verified compliance violations",
    ["category", "severity"],
)

VERIFICATION_OUTCOMES = Counter(
    "voiceguard_verification_outcomes_total",
    "Candidate finding verification outcomes",
    ["status"],
)

AUDIT_DURATION_SECONDS = Histogram(
    "voiceguard_audit_duration_seconds",
    "End-to-end audit processing duration in seconds",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

ACTIVE_AUDIT_JOBS = Gauge(
    "voiceguard_active_audit_jobs",
    "Number of currently running audit jobs in this process",
)


def render_prometheus_metrics() -> bytes:
    """Render Prometheus exposition text format."""
    return generate_latest()

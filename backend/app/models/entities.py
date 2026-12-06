"""Normalized SQLAlchemy 2.x ORM models for VoiceGuard AI."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    DDL,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import (
    AuditStatus,
    ComplianceOutcome,
    DetectionMethod,
    IngestionSource,
    JobStatus,
    PolicyCategory,
    Severity,
    UserRole,
    VerificationStatus,
)


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    agents: Mapped[list["VoiceAgent"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")
    policies: Mapped[list["Policy"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_user_tenant_email"),
        Index("ix_users_email", "email"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default=UserRole.AUDITOR.value)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")


class VoiceAgent(Base):
    __tablename__ = "voice_agents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_agent_id", name="uq_agent_tenant_ext_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_agent_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain: Mapped[str] = mapped_column(String(120), nullable=False, default="financial_services")
    model_name: Mapped[str] = mapped_column(String(120), nullable=False, default="voice-agent-v1")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="agents")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="agent")


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_conversation_tenant_idempotency"),
        Index("ix_conversations_tenant_created", "tenant_id", "created_at"),
        Index("ix_conversations_tenant_status", "tenant_id", "audit_status", "compliance_outcome"),
        Index("ix_conversations_tenant_risk", "tenant_id", "risk_score"),
        Index("ix_conversations_tenant_created_status", "tenant_id", "created_at", "audit_status"),
        CheckConstraint("risk_score >= 0.0 AND risk_score <= 100.0", name="ck_conversation_risk_range"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("voice_agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_call_id: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default=IngestionSource.REST_API.value)

    raw_transcript: Mapped[str] = mapped_column(Text, nullable=False, default="")
    normalized_transcript: Mapped[str] = mapped_column(Text, nullable=False, default="")
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en")
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    audio_file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Provenance of the transcript text. `transcription_simulated` is True whenever the text was
    # NOT produced by speech recognition of the stored audio (demo mode / caller-supplied text).
    transcription_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    transcription_simulated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Machine-readable reasons for the current compliance_outcome (e.g. UNRESOLVED_REJECTED_FINDINGS)
    outcome_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    audit_status: Mapped[str] = mapped_column(String(40), nullable=False, default=AuditStatus.PENDING.value)
    compliance_outcome: Mapped[str] = mapped_column(
        String(40), nullable=False, default=ComplianceOutcome.PENDING.value
    )
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    violation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_violation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unverified_finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    highest_severity: Mapped[str | None] = mapped_column(String(20), nullable=True)

    policy_version_bundle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    evaluator_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    audited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    agent: Mapped["VoiceAgent | None"] = relationship(back_populates="conversations")
    segments: Mapped[list["TranscriptSegment"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="TranscriptSegment.segment_index"
    )
    jobs: Mapped[list["AuditJob"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")
    findings: Mapped[list["AuditFinding"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")
    # Audit events intentionally have NO foreign key to conversations and no ORM cascade, so
    # deleting a conversation can never delete (or null out) its immutable history.
    events: Mapped[list["AuditEvent"]] = relationship(
        primaryjoin="Conversation.id == foreign(AuditEvent.conversation_id)",
        viewonly=True,
        order_by="AuditEvent.created_at",
    )


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        UniqueConstraint("conversation_id", "segment_index", name="uq_segment_conv_idx"),
        Index("ix_segments_conv_idx", "conversation_id", "segment_index"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(80), nullable=False, default="unknown")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="segments")


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_policy_tenant_code"),
        Index("ix_policies_tenant_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False, default=PolicyCategory.MISLEADING_CLAIM.value)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default=Severity.HIGH.value)
    detection_method: Mapped[str] = mapped_column(
        String(40), nullable=False, default=DetectionMethod.HYBRID.value
    )
    rule_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    criticality_weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="policies")
    versions: Mapped[list["PolicyVersion"]] = relationship(
        back_populates="policy", cascade="all, delete-orphan", order_by="PolicyVersion.version.desc()"
    )


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version", name="uq_policy_version_num"),
        Index("ix_policy_versions_policy_ver", "policy_id", "version"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    policy_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("policies.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    detection_method: Mapped[str] = mapped_column(String(40), nullable=False)
    rule_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    criticality_weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    policy: Mapped["Policy"] = relationship(back_populates="versions")


class AuditJob(Base):
    __tablename__ = "audit_jobs"
    __table_args__ = (
        Index("ix_audit_jobs_conv_status", "conversation_id", "status"),
        Index("ix_audit_jobs_tenant_status", "tenant_id", "status"),
        Index("ix_audit_jobs_status_next_dispatch", "status", "next_dispatch_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    celery_task_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default=JobStatus.QUEUED.value)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    policy_version_bundle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    evaluator_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    verifier_version: Mapped[str | None] = mapped_column(String(100), nullable=True)

    processing_duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Broker dispatch bookkeeping: lets the recovery sweep avoid re-sending jobs that are merely
    # waiting in a long backlog (see workers/tasks.py::recover_stale_jobs).
    dispatch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Earliest time the recovery sweep may re-send this job (exponential backoff per dispatch).
    next_dispatch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="jobs")
    findings: Mapped[list["AuditFinding"]] = relationship(back_populates="audit_job", cascade="all, delete-orphan")


class AuditFinding(Base):
    __tablename__ = "audit_findings"
    __table_args__ = (
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_finding_confidence_range"),
        Index("ix_findings_conv_verif", "conversation_id", "verification_status"),
        Index("ix_findings_tenant_cat", "tenant_id", "category"),
        Index("ix_findings_tenant_verif_sev", "tenant_id", "verification_status", "severity"),
        Index("ix_findings_tenant_policy_verif", "tenant_id", "policy_code", "verification_status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    audit_job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("policies.id", ondelete="SET NULL"), nullable=True
    )
    policy_version_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("policy_versions.id", ondelete="SET NULL"), nullable=True
    )

    policy_code: Mapped[str] = mapped_column(String(80), nullable=False)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_quote: Mapped[str] = mapped_column(Text, nullable=False)
    speaker: Mapped[str] = mapped_column(String(80), nullable=False, default="agent")
    timestamp_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp_end: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_engine: Mapped[str] = mapped_column(String(40), nullable=False, default="deterministic")
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=VerificationStatus.UNVERIFIED.value
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    conversation: Mapped["Conversation"] = relationship(back_populates="findings")
    audit_job: Mapped["AuditJob"] = relationship(back_populates="findings")
    verification_result: Mapped["VerificationResult | None"] = relationship(
        back_populates="finding", uselist=False, cascade="all, delete-orphan"
    )


class VerificationResult(Base):
    __tablename__ = "verification_results"
    __table_args__ = (
        Index("ix_verification_job", "audit_job_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    audit_job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False
    )
    finding_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("audit_findings.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    evidence_matched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    policy_ref_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timestamp_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    confidence_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    contradiction_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    finding: Mapped["AuditFinding"] = relationship(back_populates="verification_result")


class AuditEvent(Base):
    """Append-only audit history event.

    Immutability is enforced in three layers (see docs/invariants.md, Invariant 4):
      1. ORM: before_update / before_delete listeners raise.
      2. Database triggers (SQLite + PostgreSQL) reject UPDATE and DELETE (and TRUNCATE on
         PostgreSQL) from ANY client, including bulk statements and raw SQL.
      3. Optional least-privilege grants for the application DB role (migration 0002).
    A superuser or table owner can still drop the triggers, so this is tamper-RESISTANT, not
    tamper-proof.

    `conversation_id` and `audit_job_id` are deliberately plain indexed UUID columns, NOT foreign
    keys: a FK with CASCADE would delete history with the conversation, and SET NULL / CASCADE
    actions would be UPDATE/DELETE operations that the triggers must reject. `tenant_id` keeps a
    RESTRICT foreign key so a tenant with audit history cannot be deleted out from under it.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_tenant_created", "tenant_id", "created_at"),
        Index("ix_audit_events_conv_created", "conversation_id", "created_at"),
        Index("ix_audit_events_tenant_type", "tenant_id", "event_type", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    audit_job_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    policy_version_bundle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    evaluator_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    verifier_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProcessingMetric(Base):
    __tablename__ = "processing_metrics"
    __table_args__ = (
        Index("ix_metrics_tenant_recorded", "tenant_id", "recorded_at"),
        Index("ix_metrics_tenant_recorded_total", "tenant_id", "recorded_at", "total_duration_ms"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    audit_job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False
    )
    transcription_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    policy_engine_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ai_evaluator_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    verification_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_duration_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


@event.listens_for(AuditEvent, "before_update")
def _prevent_audit_event_update(_mapper: Any, _connection: Any, _target: Any) -> None:
    raise ValueError("AuditEvent is append-only and cannot be updated.")


@event.listens_for(AuditEvent, "before_delete")
def _prevent_audit_event_delete(_mapper: Any, _connection: Any, _target: Any) -> None:
    raise ValueError("AuditEvent is append-only and cannot be deleted.")


# --- Database-level enforcement (applies to bulk ORM statements and raw SQL as well) ----------
AUDIT_EVENTS_SQLITE_TRIGGERS: tuple[str, ...] = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_update
    BEFORE UPDATE ON audit_events
    BEGIN
        SELECT RAISE(ABORT, 'audit_events is append-only: UPDATE is forbidden');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_delete
    BEFORE DELETE ON audit_events
    BEGIN
        SELECT RAISE(ABORT, 'audit_events is append-only: DELETE is forbidden');
    END
    """,
)

AUDIT_EVENTS_POSTGRES_STATEMENTS: tuple[str, ...] = (
    """
    CREATE OR REPLACE FUNCTION voiceguard_audit_events_immutable() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'audit_events is append-only: %% is forbidden', TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS trg_audit_events_no_update_delete ON audit_events",
    """
    CREATE TRIGGER trg_audit_events_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION voiceguard_audit_events_immutable()
    """,
    "DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events",
    """
    CREATE TRIGGER trg_audit_events_no_truncate
    BEFORE TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION voiceguard_audit_events_immutable()
    """,
)

for _stmt in AUDIT_EVENTS_SQLITE_TRIGGERS:
    event.listen(AuditEvent.__table__, "after_create", DDL(_stmt).execute_if(dialect="sqlite"))
# NOTE: DDL() treats '%' as a format marker, hence '%%' in the PL/pgSQL message above.
for _stmt in AUDIT_EVENTS_POSTGRES_STATEMENTS:
    event.listen(AuditEvent.__table__, "after_create", DDL(_stmt).execute_if(dialect="postgresql"))

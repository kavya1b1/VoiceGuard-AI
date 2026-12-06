"""Initial VoiceGuard AI schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-04 22:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("role", sa.String(50), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "email", name="uq_user_tenant_email"),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table(
        "voice_agents",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_agent_id", sa.String(120), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("domain", sa.String(120), nullable=False),
        sa.Column("model_name", sa.String(120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "external_agent_id", name="uq_agent_tenant_ext_id"),
    )
    op.create_index("ix_voice_agents_tenant_id", "voice_agents", ["tenant_id"])
    op.create_index("ix_voice_agents_external_agent_id", "voice_agents", ["external_agent_id"])

    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), sa.ForeignKey("voice_agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_call_id", sa.String(150), nullable=True),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("raw_transcript", sa.Text(), nullable=False),
        sa.Column("normalized_transcript", sa.Text(), nullable=False),
        sa.Column("language", sa.String(20), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("audio_file_path", sa.String(500), nullable=True),
        sa.Column("file_sha256", sa.String(64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("audit_status", sa.String(40), nullable=False),
        sa.Column("compliance_outcome", sa.String(40), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("violation_count", sa.Integer(), nullable=False),
        sa.Column("verified_violation_count", sa.Integer(), nullable=False),
        sa.Column("unverified_finding_count", sa.Integer(), nullable=False),
        sa.Column("highest_severity", sa.String(20), nullable=True),
        sa.Column("policy_version_bundle", sa.String(200), nullable=True),
        sa.Column("evaluator_version", sa.String(100), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("lock_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("audited_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_conversation_tenant_idempotency"),
        sa.CheckConstraint("risk_score >= 0.0 AND risk_score <= 100.0", name="ck_conversation_risk_range"),
    )
    op.create_index("ix_conversations_tenant_id", "conversations", ["tenant_id"])
    op.create_index("ix_conversations_tenant_created", "conversations", ["tenant_id", "created_at"])
    op.create_index("ix_conversations_tenant_status", "conversations", ["tenant_id", "audit_status", "compliance_outcome"])
    op.create_index("ix_conversations_tenant_risk", "conversations", ["tenant_id", "risk_score"])

    op.create_table(
        "transcript_segments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("speaker", sa.String(80), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_time", sa.Float(), nullable=True),
        sa.Column("end_time", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.UniqueConstraint("conversation_id", "segment_index", name="uq_segment_conv_idx"),
    )
    op.create_index("ix_segments_conv_idx", "transcript_segments", ["conversation_id", "segment_index"])

    op.create_table(
        "policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("detection_method", sa.String(40), nullable=False),
        sa.Column("rule_config", sa.JSON(), nullable=False),
        sa.Column("criticality_weight", sa.Float(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_policy_tenant_code"),
    )
    op.create_index("ix_policies_tenant_enabled", "policies", ["tenant_id", "enabled"])

    op.create_table(
        "policy_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("policy_id", sa.Uuid(as_uuid=True), sa.ForeignKey("policies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("detection_method", sa.String(40), nullable=False),
        sa.Column("rule_config", sa.JSON(), nullable=False),
        sa.Column("criticality_weight", sa.Float(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("policy_id", "version", name="uq_policy_version_num"),
    )

    op.create_table(
        "audit_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("celery_task_id", sa.String(120), nullable=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(120), nullable=True),
        sa.Column("policy_version_bundle", sa.String(200), nullable=True),
        sa.Column("evaluator_version", sa.String(100), nullable=True),
        sa.Column("verifier_version", sa.String(100), nullable=True),
        sa.Column("processing_duration_ms", sa.Float(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_history", sa.JSON(), nullable=False),
        sa.Column("lock_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_audit_jobs_conv_status", "audit_jobs", ["conversation_id", "status"])
    op.create_index("ix_audit_jobs_tenant_status", "audit_jobs", ["tenant_id", "status"])

    op.create_table(
        "audit_findings",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audit_job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("policy_id", sa.Uuid(as_uuid=True), sa.ForeignKey("policies.id", ondelete="SET NULL"), nullable=True),
        sa.Column("policy_version_id", sa.Uuid(as_uuid=True), sa.ForeignKey("policy_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("policy_code", sa.String(80), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evidence_quote", sa.Text(), nullable=False),
        sa.Column("speaker", sa.String(80), nullable=False),
        sa.Column("timestamp_start", sa.Float(), nullable=True),
        sa.Column("timestamp_end", sa.Float(), nullable=True),
        sa.Column("source_engine", sa.String(40), nullable=False),
        sa.Column("verification_status", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_finding_confidence_range"),
    )
    op.create_index("ix_findings_conv_verif", "audit_findings", ["conversation_id", "verification_status"])
    op.create_index("ix_findings_tenant_cat", "audit_findings", ["tenant_id", "category"])

    op.create_table(
        "verification_results",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audit_job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("finding_id", sa.Uuid(as_uuid=True), sa.ForeignKey("audit_findings.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("evidence_matched", sa.Boolean(), nullable=False),
        sa.Column("policy_ref_valid", sa.Boolean(), nullable=False),
        sa.Column("timestamp_valid", sa.Boolean(), nullable=False),
        sa.Column("confidence_valid", sa.Boolean(), nullable=False),
        sa.Column("contradiction_detected", sa.Boolean(), nullable=False),
        sa.Column("verification_status", sa.String(30), nullable=False),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_verification_job", "verification_results", ["audit_job_id"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audit_job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("audit_jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("policy_version_bundle", sa.String(200), nullable=True),
        sa.Column("evaluator_version", sa.String(100), nullable=True),
        sa.Column("verifier_version", sa.String(100), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_events_tenant_created", "audit_events", ["tenant_id", "created_at"])
    op.create_index("ix_audit_events_conv_created", "audit_events", ["conversation_id", "created_at"])

    op.create_table(
        "processing_metrics",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audit_job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("audit_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("transcription_ms", sa.Float(), nullable=False),
        sa.Column("policy_engine_ms", sa.Float(), nullable=False),
        sa.Column("ai_evaluator_ms", sa.Float(), nullable=False),
        sa.Column("verification_ms", sa.Float(), nullable=False),
        sa.Column("total_duration_ms", sa.Float(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_metrics_tenant_recorded", "processing_metrics", ["tenant_id", "recorded_at"])


def downgrade() -> None:
    op.drop_table("processing_metrics")
    op.drop_table("audit_events")
    op.drop_table("verification_results")
    op.drop_table("audit_findings")
    op.drop_table("audit_jobs")
    op.drop_table("policy_versions")
    op.drop_table("policies")
    op.drop_table("transcript_segments")
    op.drop_table("conversations")
    op.drop_table("voice_agents")
    op.drop_table("users")
    op.drop_table("tenants")

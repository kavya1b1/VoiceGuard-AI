"""Integrity hardening: transcript provenance, job dispatch tracking, immutable audit events.

Revision ID: 0002_integrity_hardening
Revises: 0001_initial_schema
Create Date: 2026-12-05 00:00:00

What this does
  * conversations: transcription_provider / transcription_simulated / outcome_reasons
  * audit_jobs:    dispatch_count / last_dispatched_at / next_dispatch_at (bounded re-dispatch)
  * analytics + recovery indexes
  * audit_events:  removes the CASCADE / SET NULL foreign keys to conversations and audit_jobs
                   (history must outlive them), keeps tenant FK as RESTRICT, and installs
                   BEFORE UPDATE/DELETE (row) and BEFORE TRUNCATE (statement) triggers.
  * optional least-privilege: set AUDIT_APP_ROLE=<runtime role> to REVOKE UPDATE, DELETE,
                   TRUNCATE on audit_events from that role (see scripts/db_hardening.sql).

Honest scope: triggers + revoked privileges stop the application and non-owner roles. A
superuser or the table owner can still drop the triggers, so the table is tamper-RESISTANT,
not tamper-proof.
"""

import os
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_integrity_hardening"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PG_FUNCTION = """
CREATE OR REPLACE FUNCTION voiceguard_audit_events_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only: % is forbidden', TG_OP
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$ LANGUAGE plpgsql
"""
_PG_TRIGGERS = (
    "DROP TRIGGER IF EXISTS trg_audit_events_no_update_delete ON audit_events",
    "CREATE TRIGGER trg_audit_events_no_update_delete BEFORE UPDATE OR DELETE ON audit_events "
    "FOR EACH ROW EXECUTE FUNCTION voiceguard_audit_events_immutable()",
    "DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events",
    "CREATE TRIGGER trg_audit_events_no_truncate BEFORE TRUNCATE ON audit_events "
    "FOR EACH STATEMENT EXECUTE FUNCTION voiceguard_audit_events_immutable()",
)
_SQLITE_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_update BEFORE UPDATE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only: UPDATE is forbidden'); END",
    "CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_delete BEFORE DELETE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only: DELETE is forbidden'); END",
)


# Indexes declared by the models but never created by migration 0001 (found with
# alembic.autogenerate.compare_metadata on a freshly migrated PostgreSQL database).
_MISSING_FROM_0001 = (
    ("ix_audit_findings_tenant_id", "audit_findings", ["tenant_id"]),
    ("ix_audit_jobs_celery_task_id", "audit_jobs", ["celery_task_id"]),
    ("ix_audit_jobs_tenant_id", "audit_jobs", ["tenant_id"]),
    ("ix_conversations_agent_id", "conversations", ["agent_id"]),
    ("ix_conversations_external_call_id", "conversations", ["external_call_id"]),
    ("ix_conversations_file_sha256", "conversations", ["file_sha256"]),
    ("ix_policies_tenant_id", "policies", ["tenant_id"]),
    ("ix_policy_versions_policy_ver", "policy_versions", ["policy_id", "version"]),
    ("ix_policy_versions_tenant_id", "policy_versions", ["tenant_id"]),
    ("ix_transcript_segments_tenant_id", "transcript_segments", ["tenant_id"]),
    ("ix_verification_results_tenant_id", "verification_results", ["tenant_id"]),
)


def _drop_audit_event_fks(bind) -> None:
    insp = sa.inspect(bind)
    for fk in insp.get_foreign_keys("audit_events"):
        if fk["name"]:
            op.drop_constraint(fk["name"], "audit_events", type_="foreignkey")


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # --- columns ---------------------------------------------------------------------------
    op.add_column("conversations", sa.Column("transcription_provider", sa.String(60), nullable=True))
    op.add_column("conversations", sa.Column("transcription_simulated", sa.Boolean(), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("outcome_reasons", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("audit_jobs", sa.Column("dispatch_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("audit_jobs", sa.Column("last_dispatched_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("audit_jobs", sa.Column("next_dispatch_at", sa.DateTime(timezone=True), nullable=True))

    # --- indexes (analytics aggregation + bounded recovery scans) ------------------------------
    op.create_index(
        "ix_conversations_tenant_created_status", "conversations", ["tenant_id", "created_at", "audit_status"]
    )
    op.create_index(
        "ix_audit_jobs_status_next_dispatch", "audit_jobs", ["status", "next_dispatch_at", "created_at"]
    )
    op.create_index(
        "ix_findings_tenant_verif_sev", "audit_findings", ["tenant_id", "verification_status", "severity"]
    )
    op.create_index(
        "ix_findings_tenant_policy_verif", "audit_findings", ["tenant_id", "policy_code", "verification_status"]
    )
    op.create_index(
        "ix_metrics_tenant_recorded_total", "processing_metrics", ["tenant_id", "recorded_at", "total_duration_ms"]
    )
    op.create_index(
        "ix_audit_events_tenant_type", "audit_events", ["tenant_id", "event_type", "created_at"]
    )

    existing = {ix["name"] for t in sa.inspect(bind).get_table_names() for ix in sa.inspect(bind).get_indexes(t)}
    for name, table, cols in _MISSING_FROM_0001:
        if name not in existing:
            op.create_index(name, table, cols)

    # --- audit_events: history must outlive conversations/jobs ---------------------------------
    if dialect == "postgresql":
        _drop_audit_event_fks(bind)
        op.create_foreign_key(
            "audit_events_tenant_id_fkey", "audit_events", "tenants", ["tenant_id"], ["id"], ondelete="RESTRICT"
        )
        op.execute(sa.text(_PG_FUNCTION))
        for stmt in _PG_TRIGGERS:
            op.execute(sa.text(stmt))

        role = os.environ.get("AUDIT_APP_ROLE", "").strip()
        if role:
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", role):
                raise RuntimeError("AUDIT_APP_ROLE must match [a-z_][a-z0-9_]*")
            op.execute(sa.text(f'REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM "{role}"'))
    elif dialect == "sqlite":
        # SQLite (development only) databases are created via metadata.create_all(), which already
        # omits these foreign keys; only the triggers are installed here.
        for stmt in _SQLITE_TRIGGERS:
            op.execute(sa.text(stmt))


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_events_no_update_delete ON audit_events"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS voiceguard_audit_events_immutable()"))
        # NOTE: the CASCADE foreign keys are intentionally NOT recreated: events for deleted
        # conversations may exist and re-adding the constraints would fail or delete history.
    elif dialect == "sqlite":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_events_no_update"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_events_no_delete"))

    for name, table, _cols in reversed(_MISSING_FROM_0001):
        op.drop_index(name, table_name=table)
    op.drop_index("ix_audit_events_tenant_type", table_name="audit_events")
    op.drop_index("ix_metrics_tenant_recorded_total", table_name="processing_metrics")
    op.drop_index("ix_findings_tenant_policy_verif", table_name="audit_findings")
    op.drop_index("ix_findings_tenant_verif_sev", table_name="audit_findings")
    op.drop_index("ix_audit_jobs_status_next_dispatch", table_name="audit_jobs")
    op.drop_index("ix_conversations_tenant_created_status", table_name="conversations")
    op.drop_column("audit_jobs", "next_dispatch_at")
    op.drop_column("audit_jobs", "last_dispatched_at")
    op.drop_column("audit_jobs", "dispatch_count")
    op.drop_column("conversations", "outcome_reasons")
    op.drop_column("conversations", "transcription_simulated")
    op.drop_column("conversations", "transcription_provider")

"""Repository layer enforcing tenant isolation and atomic concurrency controls."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.sql import LIKE_ESCAPE, escape_like
from app.models import (
    AuditEvent,
    AuditFinding,
    AuditJob,
    Conversation,
    Policy,
    PolicyVersion,
    ProcessingMetric,
    Tenant,
    TranscriptSegment,
    User,
    VerificationResult,
    VoiceAgent,
)
from app.models.enums import JobStatus


class TenantRepository:
    @staticmethod
    def get_by_slug(db: Session, slug: str) -> Tenant | None:
        return db.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active.is_(True)))

    @staticmethod
    def get_user_by_email(db: Session, tenant_id: UUID, email: str) -> User | None:
        return db.scalar(
            select(User).where(User.tenant_id == tenant_id, User.email == email, User.is_active.is_(True))
        )

    @staticmethod
    def get_user_by_id(db: Session, tenant_id: UUID, user_id: UUID) -> User | None:
        return db.scalar(
            select(User).where(User.tenant_id == tenant_id, User.id == user_id, User.is_active.is_(True))
        )


class ConversationRepository:
    @staticmethod
    def get_by_idempotency_key(db: Session, tenant_id: UUID, key: str) -> Conversation | None:
        return db.scalar(
            select(Conversation).where(
                Conversation.tenant_id == tenant_id,
                Conversation.idempotency_key == key,
            )
        )

    @staticmethod
    def get_by_id(db: Session, tenant_id: UUID, conversation_id: UUID) -> Conversation | None:
        return db.scalar(
            select(Conversation)
            .options(selectinload(Conversation.segments), selectinload(Conversation.agent))
            .where(Conversation.tenant_id == tenant_id, Conversation.id == conversation_id)
        )

    @staticmethod
    def get_or_create_agent(
        db: Session, tenant_id: UUID, external_agent_id: str, agent_name: str | None = None
    ) -> VoiceAgent:
        agent = db.scalar(
            select(VoiceAgent).where(
                VoiceAgent.tenant_id == tenant_id,
                VoiceAgent.external_agent_id == external_agent_id,
            )
        )
        if agent is None:
            try:
                with db.begin_nested():
                    agent = VoiceAgent(
                        tenant_id=tenant_id,
                        external_agent_id=external_agent_id,
                        name=agent_name or f"Voice Agent {external_agent_id}",
                    )
                    db.add(agent)
                    db.flush()
            except IntegrityError:
                agent = db.scalar(
                    select(VoiceAgent).where(
                        VoiceAgent.tenant_id == tenant_id,
                        VoiceAgent.external_agent_id == external_agent_id,
                    )
                )
                if agent is None:
                    raise
        return agent

    @staticmethod
    def list_conversations(
        db: Session,
        tenant_id: UUID,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        severity: str | None = None,
        category: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> tuple[list[Conversation], int]:
        stmt = select(Conversation).options(selectinload(Conversation.agent)).where(
            Conversation.tenant_id == tenant_id
        )
        count_stmt = select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant_id)

        if search:
            pattern = f"%{escape_like(search.strip())}%"
            cond = (
                Conversation.external_call_id.ilike(pattern, escape=LIKE_ESCAPE)
                | Conversation.normalized_transcript.ilike(pattern, escape=LIKE_ESCAPE)
                | Conversation.idempotency_key.ilike(pattern, escape=LIKE_ESCAPE)
            )
            stmt = stmt.where(cond)
            count_stmt = count_stmt.where(cond)

        if severity:
            stmt = stmt.where(Conversation.highest_severity == severity)
            count_stmt = count_stmt.where(Conversation.highest_severity == severity)

        if status:
            stmt = stmt.where(Conversation.audit_status == status)
            count_stmt = count_stmt.where(Conversation.audit_status == status)

        if outcome:
            stmt = stmt.where(Conversation.compliance_outcome == outcome)
            count_stmt = count_stmt.where(Conversation.compliance_outcome == outcome)

        if date_from:
            stmt = stmt.where(Conversation.created_at >= date_from)
            count_stmt = count_stmt.where(Conversation.created_at >= date_from)

        if date_to:
            stmt = stmt.where(Conversation.created_at <= date_to)
            count_stmt = count_stmt.where(Conversation.created_at <= date_to)

        if category:
            subq = select(AuditFinding.conversation_id).where(
                AuditFinding.tenant_id == tenant_id,
                AuditFinding.category == category,
                AuditFinding.verification_status == "verified",
            )
            stmt = stmt.where(Conversation.id.in_(subq))
            count_stmt = count_stmt.where(Conversation.id.in_(subq))

        total = int(db.scalar(count_stmt) or 0)
        offset = (page - 1) * page_size
        items = list(
            db.scalars(
                stmt.order_by(Conversation.created_at.desc()).offset(offset).limit(page_size)
            ).all()
        )
        return items, total


class AuditJobRepository:
    @staticmethod
    def claim_job_for_execution(db: Session, job_id: UUID, worker_id: str) -> AuditJob | None:
        """Atomically claim a queued or retryable failed job via optimistic lock version."""
        job = db.scalar(select(AuditJob).where(AuditJob.id == job_id))
        if job is None:
            return None
        if job.status not in (JobStatus.QUEUED.value, JobStatus.FAILED.value):
            return None
        # A stray/duplicate broker message must not resurrect a FAILED job that already used
        # all of its attempts. (QUEUED jobs are always claimable: they are waiting for a worker.)
        if job.status == JobStatus.FAILED.value and job.attempt_count >= job.max_attempts:
            return None

        now = datetime.now(timezone.utc)
        res = db.execute(
            update(AuditJob)
            .where(
                AuditJob.id == job_id,
                AuditJob.status.in_([JobStatus.QUEUED.value, JobStatus.FAILED.value]),
                AuditJob.lock_version == job.lock_version,
            )
            .values(
                status=JobStatus.RUNNING.value,
                attempt_count=job.attempt_count + 1,
                worker_id=worker_id,
                started_at=now,
                lock_version=job.lock_version + 1,
            )
        )
        db.flush()
        if res.rowcount != 1:
            return None
        db.refresh(job)
        return job

    @staticmethod
    def get_latest_for_conversation(db: Session, tenant_id: UUID, conversation_id: UUID) -> AuditJob | None:
        return db.scalar(
            select(AuditJob)
            .where(AuditJob.tenant_id == tenant_id, AuditJob.conversation_id == conversation_id)
            .order_by(AuditJob.created_at.desc())
        )

    @staticmethod
    def append_event(
        db: Session,
        tenant_id: UUID,
        conversation_id: UUID,
        event_type: str,
        status: str,
        audit_job_id: UUID | None = None,
        policy_version_bundle: str | None = None,
        evaluator_version: str | None = None,
        verifier_version: str | None = None,
        duration_ms: float | None = None,
        retry_count: int = 0,
        error_message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        ev = AuditEvent(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            audit_job_id=audit_job_id,
            event_type=event_type,
            status=status,
            policy_version_bundle=policy_version_bundle,
            evaluator_version=evaluator_version,
            verifier_version=verifier_version,
            duration_ms=duration_ms,
            retry_count=retry_count,
            error_message=error_message,
            details=details or {},
        )
        db.add(ev)
        return ev

    @staticmethod
    def get_findings(db: Session, tenant_id: UUID, conversation_id: UUID) -> list[AuditFinding]:
        return list(
            db.scalars(
                select(AuditFinding)
                .options(selectinload(AuditFinding.verification_result))
                .where(
                    AuditFinding.tenant_id == tenant_id,
                    AuditFinding.conversation_id == conversation_id,
                )
                .order_by(AuditFinding.created_at.asc())
            ).all()
        )

    @staticmethod
    def get_audit_trail(db: Session, tenant_id: UUID, conversation_id: UUID) -> list[AuditEvent]:
        return list(
            db.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.conversation_id == conversation_id,
                )
                .order_by(AuditEvent.created_at.asc())
            ).all()
        )

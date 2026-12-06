"""Celery background worker tasks with exponential retry, DLQ, and crash recovery."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import or_, select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models import AuditJob, Conversation
from app.models.enums import AuditStatus, ComplianceOutcome, JobStatus
from app.repositories import AuditJobRepository
from app.services.audit_pipeline import AuditPipelineService
from app.services.job_dispatch import claim_redispatch, mark_dispatched
from app.workers.celery_app import celery_app

logger = get_logger("voiceguard.workers")


@celery_app.task(
    bind=True,
    name="app.workers.tasks.process_audit_job",
    max_retries=3,
    acks_late=True,
)
def process_audit_job(self, job_id_str: str) -> dict[str, str]:
    """Execute an audit job with exponential backoff retry and dead-letter transition."""
    job_id = UUID(job_id_str)
    worker_id = getattr(self.request, "hostname", None) or "celery-worker"
    db = SessionLocal()
    try:
        job = AuditPipelineService.execute_job(db, job_id, worker_id=worker_id)
        if job is None:
            return {"status": "skipped_or_claimed", "job_id": job_id_str}
        return {"status": job.status, "job_id": job_id_str}
    except Exception as exc:
        logger.error("worker_task_exception", job_id=job_id_str, error=str(exc), retry=self.request.retries)
        db.rollback()
        job = db.scalar(select(AuditJob).where(AuditJob.id == job_id))
        if job is not None:
            now = datetime.now(timezone.utc)
            history = list(job.retry_history or [])
            history.append(
                {
                    "attempt": job.attempt_count,
                    "error": str(exc),
                    "timestamp": now.isoformat(),
                }
            )
            job.retry_history = history
            job.error_code = "WORKER_EXCEPTION"
            job.error_message = str(exc)

            exhausted = self.request.retries >= self.max_retries or job.attempt_count >= job.max_attempts
            if exhausted:
                job.status = JobStatus.DEAD_LETTER.value
                job.completed_at = now
                conv = db.scalar(select(Conversation).where(Conversation.id == job.conversation_id))
                if conv is not None:
                    conv.audit_status = AuditStatus.FAILED.value
                    conv.compliance_outcome = ComplianceOutcome.FAILED.value
                    conv.outcome_reasons = ["WORKER_EXCEPTION_DEAD_LETTERED"]
                    conv.last_error = f"Dead-lettered after {job.attempt_count} attempt(s): {exc}"
                AuditJobRepository.append_event(
                    db,
                    tenant_id=job.tenant_id,
                    conversation_id=job.conversation_id,
                    audit_job_id=job.id,
                    event_type="JOB_DEAD_LETTERED",
                    status=JobStatus.DEAD_LETTER.value,
                    retry_count=self.request.retries,
                    error_message=str(exc),
                )
                db.commit()
                return {"status": JobStatus.DEAD_LETTER.value, "job_id": job_id_str}

            job.status = JobStatus.QUEUED.value
            # Celery itself re-sends the retry; record it so the sweep does not duplicate it.
            mark_dispatched(job, now)
            db.commit()

        countdown = min(60, 2 ** max(0, self.request.retries))
        raise self.retry(exc=exc, countdown=countdown)
    finally:
        db.close()


def _dead_letter(db, job: AuditJob, now: datetime, code: str, message: str, event_type: str) -> None:
    job.status = JobStatus.DEAD_LETTER.value
    job.error_code = code
    job.error_message = message
    job.completed_at = now
    conv = db.scalar(select(Conversation).where(Conversation.id == job.conversation_id))
    if conv is not None:
        conv.audit_status = AuditStatus.FAILED.value
        conv.compliance_outcome = ComplianceOutcome.FAILED.value
        conv.outcome_reasons = [code]
        conv.last_error = message
    AuditJobRepository.append_event(
        db,
        tenant_id=job.tenant_id,
        conversation_id=job.conversation_id,
        audit_job_id=job.id,
        event_type=event_type,
        status=JobStatus.DEAD_LETTER.value,
        error_message=message,
    )


@celery_app.task(name="app.workers.tasks.recover_stale_jobs")
def recover_stale_jobs(
    queued_age_seconds: int | None = None,
    running_age_seconds: int = 300,
) -> dict[str, int]:
    """Recover lost jobs without re-flooding the broker during long backlogs.

    * QUEUED jobs are re-sent only when (a) they were never successfully dispatched and are at
      least `queued_age_seconds` old, or (b) their per-job exponential backoff
      (`next_dispatch_at`) has elapsed. Each sweep handles at most `recovery_batch_size` jobs,
      oldest first, and reserves each re-send atomically (optimistic lock) so overlapping
      sweeps cannot duplicate it. After `queued_redispatch_max_attempts` sends the job is
      dead-lettered visibly instead of being re-sent forever.
    * RUNNING jobs older than `running_age_seconds` are treated as worker-lost.
    """
    settings = get_settings()
    if queued_age_seconds is None:
        queued_age_seconds = min(30, settings.queued_redispatch_after_seconds)
    batch = settings.recovery_batch_size
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    queued_cutoff = now - timedelta(seconds=queued_age_seconds)
    running_cutoff = now - timedelta(seconds=running_age_seconds)
    requeued = 0
    dead_lettered = 0
    skipped_backoff = 0
    try:
        # ---- RUNNING jobs whose worker vanished -------------------------------------------
        stale_running = list(
            db.scalars(
                select(AuditJob)
                .where(AuditJob.status == JobStatus.RUNNING.value, AuditJob.started_at <= running_cutoff)
                .order_by(AuditJob.started_at.asc())
                .limit(batch)
            ).all()
        )
        for job in stale_running:
            if job.attempt_count >= job.max_attempts:
                _dead_letter(
                    db, job, now, "WORKER_LOST_MAX_ATTEMPTS",
                    "Worker timed out/crashed and exceeded max attempts.", "JOB_RECOVERY_DEAD_LETTERED",
                )
                dead_lettered += 1
                continue
            job.status = JobStatus.QUEUED.value
            job.error_code = "WORKER_RECOVERY_REQUEUED"
            AuditJobRepository.append_event(
                db,
                tenant_id=job.tenant_id,
                conversation_id=job.conversation_id,
                audit_job_id=job.id,
                event_type="JOB_RECOVERED",
                status=JobStatus.QUEUED.value,
            )
            mark_dispatched(job, now)
            db.commit()
            try:
                process_audit_job.delay(str(job.id))
                requeued += 1
            except Exception as exc:  # broker down: stay QUEUED, retry on a later sweep
                logger.warning("recovery_dispatch_failed", job_id=str(job.id), error=str(exc))
                job.next_dispatch_at = now
                db.commit()

        # ---- QUEUED jobs that were never delivered / whose backoff elapsed ---------------
        stale_queued = list(
            db.scalars(
                select(AuditJob)
                .where(
                    AuditJob.status == JobStatus.QUEUED.value,
                    or_(
                        AuditJob.next_dispatch_at.is_(None) & (AuditJob.created_at <= queued_cutoff),
                        AuditJob.next_dispatch_at <= now,
                    ),
                )
                .order_by(AuditJob.created_at.asc())
                .limit(batch)
            ).all()
        )
        for job in stale_queued:
            if (job.dispatch_count or 0) >= settings.queued_redispatch_max_attempts:
                _dead_letter(
                    db, job, now, "REDISPATCH_EXHAUSTED",
                    f"Job was dispatched {job.dispatch_count} times but no worker claimed it.",
                    "JOB_REDISPATCH_EXHAUSTED",
                )
                dead_lettered += 1
                db.commit()
                continue
            if not claim_redispatch(db, job, now):
                skipped_backoff += 1
                db.rollback()
                continue
            AuditJobRepository.append_event(
                db,
                tenant_id=job.tenant_id,
                conversation_id=job.conversation_id,
                audit_job_id=job.id,
                event_type="JOB_RECOVERY_DISPATCH",
                status=JobStatus.QUEUED.value,
                details={"dispatch_count": (job.dispatch_count or 0) + 1},
            )
            db.commit()
            try:
                process_audit_job.delay(str(job.id))
                requeued += 1
            except Exception as exc:
                logger.warning("recovery_dispatch_failed", job_id=str(job.id), error=str(exc))

        db.commit()
        return {"requeued": requeued, "dead_lettered": dead_lettered, "skipped": skipped_backoff}
    finally:
        db.close()

"""Dispatch bookkeeping shared by ingestion, workers and the stale-job recovery sweep.

Why this exists: the recovery sweep runs every 30 s. Re-sending every job that is merely
"older than N seconds and still QUEUED" re-enqueues the entire backlog on every sweep during a
long backlog, growing the broker queue without bound (the claim guard prevents double
*execution* but not queue bloat). Instead each dispatch records `last_dispatched_at` and a
backoff-based `next_dispatch_at`; the sweep only re-sends jobs whose backoff has elapsed, in
bounded batches, claimed atomically via optimistic locking.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AuditJob
from app.models.enums import JobStatus

MAX_BACKOFF_SECONDS = 3600


def backoff_seconds(dispatch_count: int) -> int:
    """Delay before the next re-send is allowed: base * 2^(n-1), capped at one hour."""
    base = get_settings().queued_redispatch_after_seconds
    return int(min(MAX_BACKOFF_SECONDS, base * (2 ** max(0, dispatch_count - 1))))


def mark_dispatched(job: AuditJob, now: datetime | None = None) -> None:
    """Record that a broker message for this job has just been sent."""
    now = now or datetime.now(timezone.utc)
    job.dispatch_count = (job.dispatch_count or 0) + 1
    job.last_dispatched_at = now
    job.next_dispatch_at = now + timedelta(seconds=backoff_seconds(job.dispatch_count))


def claim_redispatch(db: Session, job: AuditJob, now: datetime) -> bool:
    """Atomically reserve the right to re-send a QUEUED job (optimistic lock on lock_version).

    Returns False when another sweeper (or a worker claiming the job) got there first, so
    overlapping sweeps can never both re-send the same job.
    """
    new_count = (job.dispatch_count or 0) + 1
    res = db.execute(
        update(AuditJob)
        .where(
            AuditJob.id == job.id,
            AuditJob.status == JobStatus.QUEUED.value,
            AuditJob.lock_version == job.lock_version,
        )
        .values(
            dispatch_count=new_count,
            last_dispatched_at=now,
            next_dispatch_at=now + timedelta(seconds=backoff_seconds(new_count)),
            lock_version=job.lock_version + 1,
        )
    )
    db.flush()
    return res.rowcount == 1

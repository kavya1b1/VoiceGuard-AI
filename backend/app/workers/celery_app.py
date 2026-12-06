"""Celery application and reliability configuration for VoiceGuard AI."""

from celery import Celery
from kombu import Exchange, Queue

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "voiceguard",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

default_exchange = Exchange("voiceguard", type="direct")
dlq_exchange = Exchange("voiceguard.dlq", type="direct")

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    # With acks_late on a Redis broker, a task running longer than the visibility timeout is
    # redelivered to another worker (duplicate execution). Keep it above the longest audit.
    broker_transport_options={"visibility_timeout": settings.celery_visibility_timeout_seconds},
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_always_eager=settings.celery_task_always_eager,
    task_queues=(
        Queue("voiceguard.audits", default_exchange, routing_key="voiceguard.audits"),
        Queue("voiceguard.dlq", dlq_exchange, routing_key="voiceguard.dlq"),
    ),
    task_default_queue="voiceguard.audits",
    task_default_exchange="voiceguard",
    task_default_routing_key="voiceguard.audits",
    beat_schedule={
        "recover-stale-audit-jobs": {
            "task": "app.workers.tasks.recover_stale_jobs",
            "schedule": 30.0,
        }
    },
)

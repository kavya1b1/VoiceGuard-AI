"""Priority 5 regression tests: Redis-atomic rate limiting and bounded stale-job recovery."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import time

import fakeredis
from fastapi import HTTPException
import pytest
import redis
from sqlalchemy import select

from app.core.config import get_settings
from app.core.rate_limit import RedisRateLimiter, client_ip, rate_limiter
from app.models import AuditEvent, AuditJob, Conversation
from app.models.enums import AuditStatus, ComplianceOutcome, JobStatus
from app.schemas.conversation import ConversationIngestRequest
from app.services.ingestion_service import IngestionService
from app.services.job_dispatch import backoff_seconds, mark_dispatched

REAL_REDIS = os.environ.get("TEST_REDIS_URL")


@pytest.fixture(params=["fakeredis", pytest.param("real", marks=pytest.mark.skipif(not REAL_REDIS, reason="TEST_REDIS_URL not set"))])
def limiter_client(request):
    if request.param == "fakeredis":
        c = fakeredis.FakeRedis(server=fakeredis.FakeServer())
    else:
        c = redis.Redis.from_url(REAL_REDIS)
        c.flushdb()
    yield c
    if request.param == "real":
        c.flushdb()


# ------------------------------------------------------------------ limiter semantics
def test_allows_up_to_limit_then_blocks_with_retry_after(limiter_client):
    rl = RedisRateLimiter(limiter_client)
    assert [rl.hit("k", 3, 60).allowed for _ in range(3)] == [True, True, True]
    d = rl.hit("k", 3, 60)
    assert d.allowed is False and 1 <= d.retry_after_seconds <= 60 and d.degraded is False


def test_keys_are_isolated(limiter_client):
    rl = RedisRateLimiter(limiter_client)
    for _ in range(2):
        rl.hit("a", 2, 60)
    assert rl.hit("a", 2, 60).allowed is False
    assert rl.hit("b", 2, 60).allowed is True


def test_window_slides_and_rejected_hits_are_not_recorded(limiter_client):
    rl = RedisRateLimiter(limiter_client)
    assert rl.hit("w", 2, 1).allowed and rl.hit("w", 2, 1).allowed
    for _ in range(50):  # hammering while blocked must not extend the block
        assert rl.hit("w", 2, 1).allowed is False
    time.sleep(1.15)
    assert rl.hit("w", 2, 1).allowed is True


def test_atomic_under_concurrency_exactly_limit_admitted(limiter_client):
    rl = RedisRateLimiter(limiter_client)
    with ThreadPoolExecutor(max_workers=32) as ex:
        results = list(ex.map(lambda _: rl.hit("race", 50, 60).allowed, range(400)))
    assert sum(results) == 50, "check-and-record must be atomic: never more than `limit` admitted"


def test_limit_is_shared_across_independent_app_nodes(limiter_client):
    node_a, node_b = RedisRateLimiter(limiter_client), RedisRateLimiter(limiter_client)
    admitted = sum(n.hit("shared", 10, 60).allowed for _ in range(10) for n in (node_a, node_b))
    assert admitted == 10  # an in-memory per-process limiter would have admitted 20


def test_old_in_memory_limiter_is_gone():
    import app.api.deps as deps

    assert not hasattr(deps, "SlidingWindowRateLimiter")


# ------------------------------------------------------------------ failure policy
class _DeadRedis:
    def register_script(self, *_a, **_k):
        def _call(*_a, **_k):
            raise redis.ConnectionError("down")

        return _call


def test_fail_open_in_development(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    d = RedisRateLimiter(_DeadRedis()).hit("x", 1, 60)
    assert d.allowed is True and d.degraded is True


def test_fail_closed_in_production_returns_503(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "Zk3!pQ9vXw2LmN8aRt5Yb7Hc1Df6GjUe0Ox4Is")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv("ALLOW_DEMO_PROVIDERS_IN_PRODUCTION", "true")
    monkeypatch.setenv("CELERY_TASK_ALWAYS_EAGER", "false")
    get_settings.cache_clear()
    with pytest.raises(HTTPException) as exc:
        RedisRateLimiter(_DeadRedis()).check("x", 1, 60)
    assert exc.value.status_code == 503
    get_settings.cache_clear()


def test_explicit_override_wins(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("RATE_LIMIT_FAIL_OPEN", "false")
    get_settings.cache_clear()
    assert RedisRateLimiter(_DeadRedis()).hit("x", 1, 60).allowed is False
    get_settings.cache_clear()


# ------------------------------------------------------------------ HTTP integration
def test_http_429_with_retry_after_and_shared_state(client, seeded_tenants, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "3")
    get_settings.cache_clear()
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    codes = [client.get("/api/v1/conversations", headers=hdrs).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    r = client.get("/api/v1/conversations", headers=hdrs)
    assert int(r.headers["Retry-After"]) >= 1


def test_login_bruteforce_is_throttled(client, seeded_tenants, monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    body = {"email": "admin@alpha.voiceguard.ai", "password": "wrong-password", "tenant_slug": "tenant-alpha"}
    codes = [client.post("/api/v1/auth/login", json=body).status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


def test_x_forwarded_for_only_trusted_behind_proxy(monkeypatch):
    class _Req:
        headers = {"x-forwarded-for": "6.6.6.6, 10.0.0.9"}

        class client:  # noqa: N801
            host = "172.16.0.1"

    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "0")
    get_settings.cache_clear()
    assert client_ip(_Req()) == "172.16.0.1"  # spoofable header ignored by default
    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "1")
    get_settings.cache_clear()
    assert client_ip(_Req()) == "10.0.0.9"  # the hop added by OUR proxy, not the client-supplied one


# ------------------------------------------------------------------ stale queued job recovery
@pytest.fixture()
def recovery_env(session_factory, seeded_tenants, monkeypatch):
    from app.workers import tasks as worker_tasks

    monkeypatch.setattr(worker_tasks, "SessionLocal", session_factory)
    sent: list[str] = []
    monkeypatch.setattr(worker_tasks.process_audit_job, "delay", lambda jid: sent.append(jid))
    monkeypatch.setenv("QUEUED_REDISPATCH_AFTER_SECONDS", "300")
    monkeypatch.setenv("QUEUED_REDISPATCH_MAX_ATTEMPTS", "4")
    monkeypatch.setenv("RECOVERY_BATCH_SIZE", "100")
    get_settings.cache_clear()
    return worker_tasks, sent, session_factory, seeded_tenants["alpha"]["tenant"]


def _make_jobs(session_factory, tenant, n, created_ago=3600):
    ids = []
    s = session_factory()
    try:
        for i in range(n):
            conv, job, _ = IngestionService.ingest_transcript(
                db=s, tenant_id=tenant.id,
                req=ConversationIngestRequest(external_call_id=f"BK-{i}", transcript="Agent: hi", process_sync=False),
                dispatch_async=False,
            )
            job.created_at = datetime.now(timezone.utc) - timedelta(seconds=created_ago)
            ids.append(str(job.id))
        s.commit()
    finally:
        s.close()
    return ids


def test_long_backlog_is_not_redispatched_every_sweep(recovery_env):
    wt, sent, SF, tenant = recovery_env
    ids = _make_jobs(SF, tenant, 20)  # never dispatched (broker was down) -> eligible once
    r1 = wt.recover_stale_jobs(queued_age_seconds=30)
    assert r1["requeued"] == 20 and sorted(sent) == sorted(ids)
    sent.clear()
    # many sweeps during the same backlog: NOTHING is re-sent until each job's backoff elapses
    for _ in range(10):
        assert wt.recover_stale_jobs(queued_age_seconds=30)["requeued"] == 0
    assert sent == []


def test_backoff_grows_and_jobs_are_redispatched_after_it_elapses(recovery_env):
    wt, sent, SF, tenant = recovery_env
    _make_jobs(SF, tenant, 1)
    gaps = []
    for expected_count in (1, 2, 3):
        assert wt.recover_stale_jobs(queued_age_seconds=30)["requeued"] == 1
        with SF() as s:
            job = s.scalars(select(AuditJob)).one()
            assert job.dispatch_count == expected_count
            gaps.append((job.next_dispatch_at - job.last_dispatched_at).total_seconds())
            job.next_dispatch_at = datetime.now(timezone.utc) - timedelta(seconds=1)  # time passes
            s.commit()
    assert gaps == [300, 600, 1200]


def test_batch_limit_bounds_each_sweep(recovery_env, monkeypatch):
    wt, sent, SF, tenant = recovery_env
    monkeypatch.setenv("RECOVERY_BATCH_SIZE", "5")
    get_settings.cache_clear()
    _make_jobs(SF, tenant, 12)
    assert wt.recover_stale_jobs(queued_age_seconds=30)["requeued"] == 5
    assert wt.recover_stale_jobs(queued_age_seconds=30)["requeued"] == 5
    assert wt.recover_stale_jobs(queued_age_seconds=30)["requeued"] == 2
    assert len(set(sent)) == 12  # each job exactly once


def test_exhausted_redispatch_dead_letters_visibly_not_forever(recovery_env):
    wt, sent, SF, tenant = recovery_env
    _make_jobs(SF, tenant, 1)
    for _ in range(4):  # max attempts = 4
        wt.recover_stale_jobs(queued_age_seconds=30)
        with SF() as s:
            job = s.scalars(select(AuditJob)).one()
            job.next_dispatch_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            s.commit()
    sent.clear()
    res = wt.recover_stale_jobs(queued_age_seconds=30)
    assert res["dead_lettered"] == 1 and sent == []
    with SF() as s:
        job = s.scalars(select(AuditJob)).one()
        conv = s.scalars(select(Conversation)).one()
        assert job.status == JobStatus.DEAD_LETTER.value and job.error_code == "REDISPATCH_EXHAUSTED"
        assert conv.audit_status == AuditStatus.FAILED.value
        assert conv.compliance_outcome == ComplianceOutcome.FAILED.value  # never compliant
        assert any(e.event_type == "JOB_REDISPATCH_EXHAUSTED" for e in s.scalars(select(AuditEvent)))


def test_overlapping_sweeps_cannot_double_send(recovery_env):
    """Optimistic lock: only one of two racing sweepers wins the right to re-send a job."""
    from app.services.job_dispatch import claim_redispatch

    wt, sent, SF, tenant = recovery_env
    _make_jobs(SF, tenant, 1)
    s1, s2 = SF(), SF()
    try:
        j1 = s1.scalars(select(AuditJob)).one()
        j2 = s2.scalars(select(AuditJob)).one()
        now = datetime.now(timezone.utc)
        assert claim_redispatch(s1, j1, now) is True
        s1.commit()
        assert claim_redispatch(s2, j2, now) is False  # stale lock_version -> lost the race
    finally:
        s1.close()
        s2.close()


def test_worker_claim_wins_race_against_recovery(recovery_env):
    """A job claimed by a worker (RUNNING) is never re-sent by recovery."""
    wt, sent, SF, tenant = recovery_env
    ids = _make_jobs(SF, tenant, 1)
    with SF() as s:
        job = s.scalars(select(AuditJob)).one()
        job.status = JobStatus.RUNNING.value
        job.started_at = datetime.now(timezone.utc)
        s.commit()
    assert wt.recover_stale_jobs(queued_age_seconds=0, running_age_seconds=3600)["requeued"] == 0
    assert sent == []


def test_exhausted_failed_job_is_not_reclaimed_by_stray_message(session_factory, seeded_tenants):
    from app.repositories import AuditJobRepository

    s = session_factory()
    conv, job, _ = IngestionService.ingest_transcript(
        db=s, tenant_id=seeded_tenants["alpha"]["tenant"].id,
        req=ConversationIngestRequest(transcript="Agent: hi", process_sync=False), dispatch_async=False,
    )
    job.status, job.attempt_count, job.max_attempts = JobStatus.FAILED.value, 3, 3
    s.commit()
    assert AuditJobRepository.claim_job_for_execution(s, job.id, "w1") is None
    s.close()


def test_initial_dispatch_records_bookkeeping_and_backoff_function():
    j = AuditJob()
    mark_dispatched(j)
    assert j.dispatch_count == 1 and j.last_dispatched_at and j.next_dispatch_at > j.last_dispatched_at
    assert [backoff_seconds(n) for n in (1, 2, 3, 10)] == [300, 600, 1200, 3600]


def test_sweep_still_recovers_stale_running_jobs(recovery_env):
    wt, sent, SF, tenant = recovery_env
    ids = _make_jobs(SF, tenant, 1)
    with SF() as s:
        job = s.scalars(select(AuditJob)).one()
        job.status = JobStatus.RUNNING.value
        job.attempt_count = 1
        job.started_at = datetime.now(timezone.utc) - timedelta(hours=1)
        s.commit()
    assert wt.recover_stale_jobs(queued_age_seconds=30, running_age_seconds=60)["requeued"] == 1
    assert sent == ids

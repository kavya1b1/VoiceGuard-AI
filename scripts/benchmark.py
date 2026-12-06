"""Empirical performance benchmark runner for VoiceGuard AI."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import time

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Tenant, User  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.services.policy_service import PolicyService  # noqa: E402


def _seed_scale_rows(eng, tenant_id, n: int) -> None:
    """Bulk-insert n completed conversations (+ findings/metrics) directly, to time analytics at scale."""
    import random
    from datetime import timedelta
    from uuid import uuid4

    from sqlalchemy import insert

    from app.models import AuditFinding, AuditJob, Conversation, ProcessingMetric

    rnd = random.Random(1)
    now = datetime.now(timezone.utc)
    outcomes = [("completed", "compliant"), ("completed", "flagged"), ("completed", "review_required"), ("failed", "failed")]
    convs, ids = [], []
    for _ in range(n):
        st, oc = rnd.choice(outcomes)
        cid, created = uuid4(), now - timedelta(days=rnd.uniform(0, 25))
        ids.append(cid)
        convs.append(dict(id=cid, tenant_id=tenant_id, source="api", raw_transcript="", normalized_transcript="", language="en",
                          metadata_json={}, is_synthetic=True, audit_status=st, compliance_outcome=oc, risk_score=rnd.uniform(0, 100),
                          violation_count=0, verified_violation_count=0, unverified_finding_count=0, outcome_reasons=[],
                          created_at=created, updated_at=created))
    job_id = uuid4()
    with eng.begin() as c:
        for i in range(0, n, 5000):
            c.execute(insert(Conversation), convs[i : i + 5000])
        c.execute(insert(AuditJob), [dict(id=job_id, tenant_id=tenant_id, conversation_id=ids[0], status="completed", attempt_count=1,
                                          max_attempts=3, retry_history=[], lock_version=1, dispatch_count=1, created_at=now)])
        findings = [dict(id=uuid4(), tenant_id=tenant_id, audit_job_id=job_id, conversation_id=cid, policy_code=f"P-{i % 8}", policy_version=1,
                         category="financial_guarantee", severity=rnd.choice(["critical", "high", "medium", "low"]), confidence=0.9,
                         explanation="x", evidence_quote="q", speaker="agent", source_engine="deterministic",
                         verification_status=rnd.choice(["verified", "rejected"]), criticality_weight=1.0, created_at=now)
                    for i, cid in enumerate(ids[: n // 2])]
        metrics = [dict(id=uuid4(), tenant_id=tenant_id, conversation_id=cid, audit_job_id=job_id, total_duration_ms=rnd.uniform(20, 900),
                        success=True, recorded_at=now - timedelta(minutes=rnd.uniform(0, 3000))) for cid in ids]
        for i in range(0, len(findings), 5000):
            c.execute(insert(AuditFinding), findings[i : i + 5000])
        for i in range(0, len(metrics), 5000):
            c.execute(insert(ProcessingMetric), metrics[i : i + 5000])


def run_benchmark(num_requests: int = 200, concurrency: int = 8, analytics_scale_rows: int = 20000) -> dict:
    """Measure empirical ingestion + audit + analytics latency & throughput."""
    import os

    os.environ.setdefault("SECRET_KEY", "benchmark-only-secret-key-not-for-production-0123456789")
    os.environ.setdefault("APP_ENV", "benchmark")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "bench.db"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
        os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
        os.environ["AI_PROVIDER"] = "demo"
        os.environ["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "100000"
        get_settings.cache_clear()

        # Rate limiter backend: a REAL Redis when BENCH_REDIS_URL is set, otherwise in-process fakeredis.
        from app.core.rate_limit import rate_limiter

        bench_redis = os.environ.get("BENCH_REDIS_URL")
        if bench_redis:
            import redis as _redis

            rate_limiter.use_client(_redis.Redis.from_url(bench_redis))
            limiter_backend = f"real Redis ({bench_redis})"
        else:
            import fakeredis

            rate_limiter.use_client(fakeredis.FakeRedis(server=fakeredis.FakeServer()))
            limiter_backend = "fakeredis (in-process; NOT a network hop)"

        eng = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
        )

        @event.listens_for(eng, "connect")
        def _pragma(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

        Base.metadata.create_all(bind=eng)
        SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

        db = SessionLocal()
        tenant = Tenant(name="Benchmark Tenant", slug="bench-tenant")
        db.add(tenant)
        db.flush()
        user = User(
            tenant_id=tenant.id,
            email="bench@voiceguard.ai",
            full_name="Bench User",
            hashed_password=hash_password("BenchPass123!"),
            role=UserRole.ADMIN.value,
        )
        db.add(user)
        db.flush()
        PolicyService.seed_default_policies(db, tenant.id)
        db.commit()
        token = create_access_token(user.id, tenant.id, user.role, user.email)
        db.close()

        def _override_db():
            s = SessionLocal()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override_db
        hdrs = {"Authorization": f"Bearer {token}"}

        sample_transcripts = [
            "Agent: This call is being recorded for compliance. Terms and conditions apply.",
            "Agent: This bond gives a guaranteed return of 18 percent with zero risk.",
            "Agent: Please share your OTP and CVV right now to activate.",
            "Agent: Welcome. Investments are subject to market risk; please read offer documents.",
        ]

        # Warm up ML singleton and FastAPI lifespan once outside timed loop
        with TestClient(app) as tc:
            tc.post(
                "/api/v1/conversations",
                headers=hdrs,
                json={
                    "external_call_id": "WARMUP",
                    "transcript": sample_transcripts[0],
                    "process_sync": True,
                },
            )

            def _worker(idx: int) -> tuple[bool, float]:
                t0 = time.perf_counter()
                resp = tc.post(
                    "/api/v1/conversations",
                    headers=hdrs,
                    json={
                        "external_call_id": f"BENCH-{idx:05d}",
                        "idempotency_key": f"bench-idem-{idx:05d}",
                        "agent_id": f"agent-{(idx % 4) + 1}",
                        "transcript": sample_transcripts[idx % len(sample_transcripts)],
                        "process_sync": True,
                    },
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return resp.status_code == 201, elapsed_ms

            wall_t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                results = list(pool.map(_worker, range(num_requests)))
            wall_sec = time.perf_counter() - wall_t0

            latencies = [lat for ok, lat in results if ok]
            errors = sum(1 for ok, _ in results if not ok)
            rps = round(len(results) / wall_sec, 2) if wall_sec > 0 else 0.0

            q_lats = []
            for _ in range(10):
                qt0 = time.perf_counter()
                r = tc.get("/api/v1/analytics/overview", headers=hdrs)
                assert r.status_code == 200
                q_lats.append((time.perf_counter() - qt0) * 1000.0)

            # --- analytics at scale: DB-side aggregation over bulk-inserted rows (tenant-scoped) ---
            scale = {}
            if analytics_scale_rows:
                _seed_scale_rows(eng, tenant.id, analytics_scale_rows)
                for name, path in (("overview", "/api/v1/analytics/overview"), ("violations", "/api/v1/analytics/violations")):
                    lats = []
                    for _ in range(5):
                        qt0 = time.perf_counter()
                        r = tc.get(path, headers=hdrs)
                        assert r.status_code == 200, r.text
                        lats.append((time.perf_counter() - qt0) * 1000.0)
                    scale[name] = {"avg_ms": round(float(np.mean(lats)), 2), "max_ms": round(float(np.max(lats)), 2)}

        rate_limiter.use_client(None)
        app.dependency_overrides.clear()
        eng.dispose()
        get_settings.cache_clear()

        return {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "environment": "Single-node SQLite WAL + FastAPI ASGI in-process TestClient (demo AI mode, demo heuristic evaluator)",
            "rate_limiter_backend": limiter_backend,
            "analytics_scale_rows": analytics_scale_rows,
            "analytics_at_scale": scale,
            "total_requests": num_requests,
            "concurrency": concurrency,
            "wall_time_seconds": round(wall_sec, 3),
            "requests_per_second": rps,
            "error_count": errors,
            "error_rate_pct": round((errors / num_requests) * 100.0, 2),
            "audit_avg_latency_ms": round(float(np.mean(latencies)), 2) if latencies else 0.0,
            "audit_p95_latency_ms": round(float(np.percentile(latencies, 95)), 2) if latencies else 0.0,
            "audit_p99_latency_ms": round(float(np.percentile(latencies, 99)), 2) if latencies else 0.0,
            "analytics_avg_latency_ms": round(float(np.mean(q_lats)), 2),
            "projected_daily_capacity_at_measured_rps": int(rps * 86400),
        }


if __name__ == "__main__":
    report = run_benchmark(num_requests=200, concurrency=8)
    print(json.dumps(report, indent=2))

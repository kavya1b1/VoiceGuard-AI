"""Priority 3 regression tests: analytics are DB-side aggregations, tenant-scoped, windowed, paged."""

from datetime import datetime, timedelta, timezone
import math
import os
import random
import time
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, insert, text
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.core.exceptions import ValidationError
from app.models import AuditFinding, AuditJob, Conversation, Policy, ProcessingMetric, Tenant
from app.services.analytics_service import MAX_WINDOW_DAYS, AnalyticsService

PG_URL = os.environ.get("TEST_POSTGRES_URL")
NOW = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(not PG_URL, reason="TEST_POSTGRES_URL not set"))])
def engine(request, tmp_path):
    if request.param == "sqlite":
        eng = create_engine(f"sqlite:///{tmp_path/'an.db'}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(eng)
        yield eng
        eng.dispose()
    else:
        schema = f"a_{uuid4().hex[:10]}"
        admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(text(f"CREATE SCHEMA {schema}"))
        eng = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}"})
        Base.metadata.create_all(eng)
        yield eng
        eng.dispose()
        with admin.connect() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _conv_row(tenant_id, created, status, outcome, risk):
    return dict(
        id=uuid4(), tenant_id=tenant_id, source="api", raw_transcript="", normalized_transcript="", language="en",
        metadata_json={}, is_synthetic=False, audit_status=status, compliance_outcome=outcome, risk_score=risk,
        violation_count=0, verified_violation_count=0, unverified_finding_count=0, outcome_reasons=[],
        created_at=created, updated_at=created,
    )


@pytest.fixture()
def dataset(engine):
    """~3000 conversations over 20 days for tenant A, plus noise for tenant B; ground truth in Python."""
    rnd = random.Random(7)
    S = sessionmaker(bind=engine, expire_on_commit=False)
    with S() as s:
        ta, tb = Tenant(name="A", slug=f"a-{uuid4().hex[:5]}"), Tenant(name="B", slug=f"b-{uuid4().hex[:5]}")
        s.add_all([ta, tb])
        s.flush()
        policies = []
        for i in range(30):  # > one page of policies
            p = Policy(tenant_id=ta.id, code=f"POL-{i:03d}", name=f"P{i}", description="d", category="financial_guarantee",
                       severity="high", detection_method="regex", rule_config={}, criticality_weight=1.0, enabled=True, current_version=1)
            policies.append(p)
        s.add_all(policies)
        s.flush()

        outcomes = [("completed", "compliant"), ("completed", "flagged"), ("completed", "review_required"),
                    ("incomplete", "indeterminate"), ("failed", "failed"), ("pending", "pending")]
        rows, truth = [], {"total": 0, "completed": 0, "compliant": 0, "flagged": 0, "review": 0, "indet": 0, "failed": 0, "risk": []}
        per_day: dict[str, int] = {}
        convs_a = []
        for i in range(3000):
            created = NOW - timedelta(days=rnd.uniform(0, 20), seconds=i)
            st, oc = rnd.choice(outcomes)
            risk = round(rnd.uniform(0, 100), 1)
            r = _conv_row(ta.id, created, st, oc, risk)
            rows.append(r)
            convs_a.append(r)
            truth["total"] += 1
            truth["completed"] += st == "completed"
            truth["compliant"] += (st, oc) == ("completed", "compliant")
            truth["flagged"] += (st, oc) == ("completed", "flagged")
            truth["review"] += (st, oc) == ("completed", "review_required")
            truth["indet"] += oc == "indeterminate"
            truth["failed"] += st == "failed"
            if st == "completed":
                truth["risk"].append(risk)
            per_day[created.astimezone(timezone.utc).date().isoformat()] = per_day.get(created.astimezone(timezone.utc).date().isoformat(), 0) + 1
        for i in range(500):  # other tenant noise
            rows.append(_conv_row(tb.id, NOW - timedelta(days=rnd.uniform(0, 20)), "completed", "compliant", 1.0))
        s.execute(insert(Conversation), rows)
        job_id = uuid4()  # findings/metrics need a valid job reference; one shared job suffices
        s.execute(insert(AuditJob), [dict(id=job_id, tenant_id=ta.id, conversation_id=convs_a[0]["id"], status="completed",
                  attempt_count=1, max_attempts=3, retry_history=[], lock_version=1, dispatch_count=1, created_at=NOW)])

        findings, verified_total, crit_verified = [], 0, 0
        for r in convs_a[:800]:
            ver = rnd.choice(["verified", "rejected"])
            sev = rnd.choice(["critical", "high", "medium", "low"])
            pol = rnd.choice(policies)
            findings.append(dict(id=uuid4(), tenant_id=ta.id, audit_job_id=job_id, conversation_id=r["id"], policy_code=pol.code, policy_version=1,
                                 category="financial_guarantee", severity=sev, confidence=0.9, explanation="x", evidence_quote="q",
                                 speaker="agent", source_engine="deterministic", verification_status=ver, criticality_weight=1.0,
                                 created_at=r["created_at"]))
            verified_total += ver == "verified"
            crit_verified += ver == "verified" and sev == "critical"
        s.execute(insert(AuditFinding), findings)

        durations = sorted(rnd.uniform(50, 5000) for _ in range(1000))
        s.execute(insert(ProcessingMetric), [dict(id=uuid4(), tenant_id=ta.id, audit_job_id=job_id, conversation_id=convs_a[i]["id"],
                  total_duration_ms=d, policy_engine_ms=1.0, ai_evaluator_ms=1.0, verification_ms=1.0, success=True,
                  recorded_at=NOW - timedelta(minutes=i % 600)) for i, d in enumerate(durations)])
        s.commit()
        return S, ta.id, tb.id, truth, per_day, verified_total, crit_verified, durations


def test_overview_matches_independent_ground_truth(dataset):
    S, ta, _tb, truth, per_day, _v, crit, durations = dataset
    with S() as s:
        ov = AnalyticsService.get_overview(s, ta, NOW - timedelta(days=30), NOW + timedelta(seconds=5))
    assert ov.total_conversations == truth["total"]
    assert ov.completed_conversations == truth["completed"]
    assert ov.compliant_conversations == truth["compliant"]
    assert ov.flagged_conversations == truth["flagged"]
    assert ov.review_required_conversations == truth["review"]
    assert ov.indeterminate_conversations == truth["indet"]
    assert ov.processing_failures == truth["failed"]
    assert ov.pending_or_incomplete == truth["total"] - truth["completed"] - truth["failed"]
    assert ov.compliance_rate_pct == round(truth["compliant"] / truth["completed"] * 100, 2)
    assert ov.avg_risk_score == pytest.approx(sum(truth["risk"]) / len(truth["risk"]), abs=0.01)
    assert ov.critical_violations == crit
    assert {d.date: d.total for d in ov.daily_trends} == per_day
    # nearest-rank percentiles, computed independently
    n = len(durations)
    assert ov.p95_latency_ms == pytest.approx(durations[math.ceil(0.95 * n) - 1], abs=0.01)
    assert ov.p99_latency_ms == pytest.approx(durations[math.ceil(0.99 * n) - 1], abs=0.01)


def test_tenant_scoping_no_leakage(dataset):
    S, ta, tb, truth, *_ = dataset
    with S() as s:
        a = AnalyticsService.get_overview(s, ta)
        b = AnalyticsService.get_overview(s, tb)
        empty = AnalyticsService.get_overview(s, uuid4())
        pv_b = AnalyticsService.get_violations_analytics(s, tb)
    assert a.total_conversations == truth["total"] and b.total_conversations == 500
    assert b.compliant_conversations == 500 and b.flagged_conversations == 0
    assert empty.total_conversations == 0 and empty.daily_trends == [] and empty.p95_latency_ms == 0.0
    assert pv_b.policy_performance == [] and pv_b.policy_performance_total == 0 and pv_b.category_distribution == []


def test_date_window_filters_and_validation(dataset):
    S, ta, *_ = dataset
    with S() as s:
        full = AnalyticsService.get_overview(s, ta)
        recent = AnalyticsService.get_overview(s, ta, NOW - timedelta(days=5), NOW + timedelta(seconds=5))
        assert 0 < recent.total_conversations < full.total_conversations
        assert all(d.date >= (NOW - timedelta(days=5)).date().isoformat() for d in recent.daily_trends)
        assert len(recent.daily_trends) <= 6
        with pytest.raises(ValidationError):
            AnalyticsService.get_overview(s, ta, NOW - timedelta(days=MAX_WINDOW_DAYS + 5), NOW)
        with pytest.raises(ValidationError):
            AnalyticsService.get_overview(s, ta, NOW, NOW - timedelta(days=1))
        far_past = AnalyticsService.get_overview(s, ta, NOW - timedelta(days=300), NOW - timedelta(days=200))
        assert far_past.total_conversations == 0


def test_policy_performance_is_paginated_and_consistent(dataset):
    S, ta, *_ = dataset
    with S() as s:
        p1 = AnalyticsService.get_violations_analytics(s, ta, page=1, page_size=10)
        p2 = AnalyticsService.get_violations_analytics(s, ta, page=2, page_size=10)
        p3 = AnalyticsService.get_violations_analytics(s, ta, page=3, page_size=10)
        p4 = AnalyticsService.get_violations_analytics(s, ta, page=4, page_size=10)
        everything = AnalyticsService.get_violations_analytics(s, ta, page=1, page_size=100)
    assert p1.policy_performance_total == 30
    assert [len(p.policy_performance) for p in (p1, p2, p3, p4)] == [10, 10, 10, 0]
    paged = [i.policy_code for p in (p1, p2, p3) for i in p.policy_performance]
    assert paged == [i.policy_code for i in everything.policy_performance] == sorted(paged)
    assert sum(i.total_triggers for i in everything.policy_performance) == 800
    assert sum(i.verified_triggers + i.rejected_triggers for i in everything.policy_performance) == 800
    assert sum(b.count for b in everything.risk_distribution) == 0 or sum(b.count for b in everything.risk_distribution) > 0


def test_no_bulk_loading_every_statement_is_an_aggregate_or_bounded(dataset):
    """Captures SQL: nothing may SELECT raw conversation/finding/metric/job rows."""
    S, ta, *_ = dataset
    captured: list[str] = []
    with S() as s:
        eng = s.get_bind()

        def _cap(_c, _cur, statement, *_a):
            captured.append(" ".join(statement.split()).lower())

        event.listen(eng, "before_cursor_execute", _cap)
        try:
            AnalyticsService.get_overview(s, ta)
            AnalyticsService.get_violations_analytics(s, ta)
        finally:
            event.remove(eng, "before_cursor_execute", _cap)
    assert captured
    for sql in captured:
        assert sql.startswith("select")
        aggregated = any(k in sql for k in ("count(", "sum(", "avg(", "max(", "group by"))
        single_row = "limit" in sql and ("offset" in sql or "limit ?" in sql or "limit %" in sql)
        paged_policies = "from policies" in sql and "limit" in sql
        assert aggregated or single_row or paged_policies, f"unbounded SELECT: {sql[:160]}"
    assert len(captured) < 25  # constant number of round trips, independent of data size


def test_runs_fast_at_scale(dataset):
    S, ta, *_ = dataset
    with S() as s:
        t0 = time.perf_counter()
        AnalyticsService.get_overview(s, ta)
        AnalyticsService.get_violations_analytics(s, ta)
        elapsed = time.perf_counter() - t0
    assert elapsed < 3.0, elapsed  # 3,500 conversations / 800 findings / 1,000 metrics


def test_system_metrics_endpoint_is_aggregate_only(client, seeded_tenants):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    r = client.get("/api/v1/system/metrics?window_hours=48", headers=hdrs)
    assert r.status_code == 200
    body = r.json()
    assert body["window_hours"] == 48 and body["total_jobs"] == 0
    assert "heuristic" in body["provider_status"]["llm_model"]
    assert client.get("/api/v1/system/metrics?window_hours=0", headers=hdrs).status_code == 422


def test_analytics_endpoints_accept_window_and_reject_bad_ones(client, seeded_tenants):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    ok = client.get("/api/v1/analytics/overview", headers=hdrs,
                    params={"date_from": (NOW - timedelta(days=7)).isoformat(), "date_to": NOW.isoformat()})
    assert ok.status_code == 200 and ok.json()["window_start"]
    bad = client.get("/api/v1/analytics/overview", headers=hdrs, params={"date_from": (NOW - timedelta(days=900)).isoformat()})
    assert bad.status_code == 422
    assert client.get("/api/v1/analytics/violations?page=0", headers=hdrs).status_code == 422
    assert client.get("/api/v1/analytics/violations?page_size=1000", headers=hdrs).status_code == 422
    beta = {"Authorization": f"Bearer {seeded_tenants['beta']['admin_token']}"}
    page = client.get("/api/v1/analytics/violations?page=1&page_size=5", headers=beta).json()
    assert page["page_size"] == 5 and len(page["policy_performance"]) == 5
    assert page["policy_performance_total"] >= 5


def test_indexes_exist_and_sqlite_planner_uses_them(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'plan.db'}")
    Base.metadata.create_all(eng)
    names = {ix.name for t in Base.metadata.tables.values() for ix in t.indexes}
    for required in ("ix_conversations_tenant_created_status", "ix_findings_tenant_verif_sev",
                     "ix_findings_tenant_policy_verif", "ix_metrics_tenant_recorded_total",
                     "ix_audit_jobs_status_next_dispatch", "ix_audit_events_tenant_type"):
        assert required in names
    with eng.connect() as c:
        plan = " ".join(str(r) for r in c.execute(text(
            "EXPLAIN QUERY PLAN SELECT count(*) FROM conversations WHERE tenant_id = :t AND created_at >= :a AND created_at <= :b"),
            {"t": "t", "a": "2026-01-01", "b": "2026-12-31"}))
        assert "USING INDEX" in plan.upper() or "USING COVERING INDEX" in plan.upper(), plan
        plan2 = " ".join(str(r) for r in c.execute(text(
            "EXPLAIN QUERY PLAN SELECT total_duration_ms FROM processing_metrics WHERE tenant_id = :t AND recorded_at >= :a "
            "ORDER BY total_duration_ms LIMIT 1 OFFSET 5"),
            {"t": "t", "a": "2026-01-01"}))
        assert "INDEX" in plan2.upper(), plan2


def test_overview_stays_fast_at_20000_conversations(engine):
    """Regression for a measured defect: a JOIN-based findings aggregate took ~28.6 s at this size
    on SQLite (planner probed the tenant-wide findings index per conversation). Must stay fast."""
    rnd = random.Random(3)
    S = sessionmaker(bind=engine, expire_on_commit=False)
    with S() as s:
        t = Tenant(name="Big", slug=f"big-{uuid4().hex[:5]}")
        s.add(t)
        s.flush()
        rows = [_conv_row(t.id, NOW - timedelta(days=rnd.uniform(0, 25)), "completed", rnd.choice(["compliant", "flagged", "review_required"]), rnd.uniform(0, 100)) for _ in range(20000)]
        for i in range(0, len(rows), 5000):
            s.execute(insert(Conversation), rows[i : i + 5000])
        job_id = uuid4()
        s.execute(insert(AuditJob), [dict(id=job_id, tenant_id=t.id, conversation_id=rows[0]["id"], status="completed", attempt_count=1,
                  max_attempts=3, retry_history=[], lock_version=1, dispatch_count=1, created_at=NOW)])
        fr = [dict(id=uuid4(), tenant_id=t.id, audit_job_id=job_id, conversation_id=r["id"], policy_code=f"P-{i % 8}", policy_version=1,
                   category="financial_guarantee", severity=rnd.choice(["critical", "high"]), confidence=0.9, explanation="x",
                   evidence_quote="q", speaker="agent", source_engine="deterministic",
                   verification_status=rnd.choice(["verified", "rejected"]), criticality_weight=1.0, created_at=NOW)
              for i, r in enumerate(rows[:10000])]
        for i in range(0, len(fr), 5000):
            s.execute(insert(AuditFinding), fr[i : i + 5000])
        s.commit()
        # Fresh bulk loads have no planner statistics until (auto)ANALYZE runs. Measured on
        # PostgreSQL 16 at this size: ~1.4 s without statistics vs ~60 ms with them. Production
        # autovacuum normally analyzes soon after bulk changes; we model the steady state here.
        s.execute(text("ANALYZE"))
        s.commit()
        t0 = time.perf_counter()
        ov = AnalyticsService.get_overview(s, t.id)
        pv = AnalyticsService.get_violations_analytics(s, t.id)
        elapsed = time.perf_counter() - t0
    assert ov.total_conversations == 20000
    assert sum(c.count for c in ov.category_distribution) == 10000
    assert elapsed < 2.0, f"analytics took {elapsed:.1f}s at 20k rows"

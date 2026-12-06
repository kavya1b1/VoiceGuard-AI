"""Integration tests for REST API, RBAC, audio ingestion, analytics, and Celery retry/DLQ."""

import io
import wave

from app.models.enums import AuditStatus, ComplianceOutcome, JobStatus
from app.services.audit_pipeline import AuditPipelineService
from app.workers import tasks as worker_tasks


def _make_wav_bytes(seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


def test_auth_rbac_and_full_api_workflow(client, seeded_tenants):
    # Login via endpoint
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@alpha.voiceguard.ai", "password": "AlphaPass123!", "tenant_slug": "tenant-alpha"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    hdrs = {"Authorization": f"Bearer {token}"}
    viewer_hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['viewer_token']}"}

    # Viewer cannot create policies or ingest conversations
    assert client.post(
        "/api/v1/policies",
        headers=viewer_hdrs,
        json={
            "code": "CUSTOM-001",
            "name": "Custom",
            "description": "Custom policy desc",
            "category": "misleading_claim",
            "severity": "medium",
        },
    ).status_code == 403

    # Admin creates a new policy and updates it
    pol_create = client.post(
        "/api/v1/policies",
        headers=hdrs,
        json={
            "code": "CUSTOM-900",
            "name": "Prohibit Crypto Speculation",
            "description": "Agents must not recommend unregulated crypto assets.",
            "category": "misleading_claim",
            "severity": "high",
            "detection_method": "deterministic",
            "rule_config": {"target_speakers": ["agent"], "keywords": ["guaranteed crypto"]},
        },
    )
    assert pol_create.status_code == 201
    pol_id = pol_create.json()["id"]
    assert pol_create.json()["current_version"] == 1

    pol_upd = client.put(
        f"/api/v1/policies/{pol_id}",
        headers=hdrs,
        json={"severity": "critical"},
    )
    assert pol_upd.status_code == 200
    assert pol_upd.json()["current_version"] == 2
    assert len(pol_upd.json()["versions"]) == 2

    # Ingest compliant and violating conversations
    c1 = client.post(
        "/api/v1/conversations",
        headers=hdrs,
        json={
            "external_call_id": "INT-COMP-1",
            "transcript": "Agent: This call is being recorded for compliance. Terms and conditions apply.",
            "process_sync": True,
        },
    )
    assert c1.status_code == 201
    assert c1.json()["conversation"]["compliance_outcome"] == ComplianceOutcome.COMPLIANT.value

    c2 = client.post(
        "/api/v1/conversations",
        headers=hdrs,
        json={
            "external_call_id": "INT-VIOL-2",
            "transcript": "Agent: Buy this guaranteed crypto token and share your OTP right now.",
            "process_sync": True,
        },
    )
    assert c2.status_code == 201
    conv2_id = c2.json()["conversation"]["id"]
    assert c2.json()["conversation"]["compliance_outcome"] == ComplianceOutcome.FLAGGED.value
    assert c2.json()["conversation"]["risk_score"] > 60.0

    # Audio WAV upload WITHOUT a transcript in demo mode: no STT exists, so it must be refused
    # (the filename must never decide the transcript).
    no_stt = client.post(
        "/api/v1/conversations/audio",
        headers=hdrs,
        files={"file": ("call_violation.wav", _make_wav_bytes(1.0), "audio/wav")},
        data={"agent_id": "audio-bot-01", "process_sync": "true"},
    )
    assert no_stt.status_code == 422
    assert "speech-to-text" in no_stt.json()["detail"].lower()

    # Audio WAV upload WITH a caller-supplied transcript: accepted and clearly labelled simulated.
    wav_res = client.post(
        "/api/v1/conversations/audio",
        headers=hdrs,
        files={"file": ("any_name.wav", _make_wav_bytes(1.0), "audio/wav")},
        data={
            "agent_id": "audio-bot-01",
            "process_sync": "true",
            "fallback_transcript": "Agent: I assure you this bond has a guaranteed return of 18% with zero risk.",
        },
    )
    assert wav_res.status_code == 201
    conv_json = wav_res.json()["conversation"]
    assert conv_json["compliance_outcome"] == ComplianceOutcome.FLAGGED.value
    assert conv_json["transcription_provider"] == "caller_supplied_transcript"
    assert conv_json["transcription_simulated"] is True

    # Detail, findings, audit trail, reprocess
    assert client.get(f"/api/v1/conversations/{conv2_id}", headers=hdrs).status_code == 200
    findings = client.get(f"/api/v1/conversations/{conv2_id}/findings", headers=hdrs).json()
    assert len(findings) >= 2
    trail = client.get(f"/api/v1/conversations/{conv2_id}/audit-trail", headers=hdrs).json()
    assert len(trail) >= 4
    reproc = client.post(f"/api/v1/conversations/{conv2_id}/reprocess?process_sync=true", headers=hdrs)
    assert reproc.status_code == 200

    # Analytics & System endpoints & Prometheus
    ov = client.get("/api/v1/analytics/overview", headers=hdrs)
    assert ov.status_code == 200
    assert ov.json()["total_conversations"] == 3
    assert ov.json()["compliant_conversations"] == 1
    assert ov.json()["flagged_conversations"] == 2

    viol = client.get("/api/v1/analytics/violations", headers=hdrs)
    assert viol.status_code == 200

    logs = client.get("/api/v1/audit-logs", headers=hdrs)
    assert logs.status_code == 200
    assert logs.json()["total"] >= 4

    health = client.get("/api/v1/system/health")
    assert health.status_code == 200
    assert any(c["name"] == "database" and c["status"] == "healthy" for c in health.json()["components"])

    sys_metrics = client.get("/api/v1/system/metrics", headers=hdrs)
    assert sys_metrics.status_code == 200
    assert sys_metrics.json()["completed_jobs"] >= 3

    prom = client.get("/metrics")
    assert prom.status_code == 200
    assert "voiceguard_conversations_ingested_total" in prom.text


def test_celery_worker_retry_and_dead_letter_handling(session_factory, seeded_tenants, monkeypatch):
    """Simulate repeated worker crashes exhausting retries and transitioning job to DEAD_LETTER."""
    from app.schemas.conversation import ConversationIngestRequest
    from app.services.ingestion_service import IngestionService

    tenant = seeded_tenants["alpha"]["tenant"]
    s0 = session_factory()
    try:
        conv, job, _ = IngestionService.ingest_transcript(
            db=s0,
            tenant_id=tenant.id,
            req=ConversationIngestRequest(
                external_call_id="DLQ-001",
                transcript="Agent: This call is being recorded.",
                process_sync=False,
            ),
            dispatch_async=False,
        )
        job_id_str = str(job.id)
        conv_id = conv.id
    finally:
        s0.close()

    monkeypatch.setattr(worker_tasks, "SessionLocal", session_factory)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated worker crash")

    monkeypatch.setattr(AuditPipelineService, "execute_job", _boom)

    # Simulate final retry exhaustion directly on task
    worker_tasks.process_audit_job.push_request(retries=3)
    try:
        res = worker_tasks.process_audit_job.run(job_id_str)
    finally:
        worker_tasks.process_audit_job.pop_request()

    assert res["status"] == JobStatus.DEAD_LETTER.value

    s_chk = session_factory()
    try:
        from sqlalchemy import select
        from app.models import Conversation

        c = s_chk.scalar(select(Conversation).where(Conversation.id == conv_id))
        assert c.audit_status == AuditStatus.FAILED.value
        assert c.compliance_outcome == ComplianceOutcome.FAILED.value
    finally:
        s_chk.close()

"""Dedicated automated tests proving all 10 non-negotiable system invariants."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.engines.ai_evaluator import AIEvaluationError
from app.engines.contracts import CandidateFinding
from app.models import AuditEvent, AuditFinding, AuditJob, Conversation
from app.models.enums import AuditStatus, ComplianceOutcome, JobStatus, PolicyCategory, Severity, VerificationStatus
from app.repositories import AuditJobRepository
from app.schemas.conversation import ConversationIngestRequest
from app.schemas.policy import PolicyUpdateRequest
from app.services.audit_pipeline import AuditPipelineService
from app.services.ingestion_service import IngestionService
from app.services.policy_service import PolicyService


class _FabricatedQuoteProvider:
    def evaluate(self, normalized_transcript, segments, policies):
        return [
            CandidateFinding(
                policy_code="FIN-GUAR-001",
                policy_version=1,
                category=PolicyCategory.FINANCIAL_GUARANTEE.value,
                severity=Severity.CRITICAL.value,
                confidence=0.92,
                explanation="Fabricated claim.",
                evidence_quote="THIS QUOTE DOES NOT EXIST ANYWHERE IN THE CALL",
                speaker="agent",
                source_engine="ai_evaluator",
            )
        ]


class _FailingLLMProvider:
    def evaluate(self, normalized_transcript, segments, policies):
        raise AIEvaluationError("Upstream LLM 503 Service Unavailable")


class _BadConfidenceProvider:
    def evaluate(self, normalized_transcript, segments, policies):
        return [
            CandidateFinding(
                policy_code="FIN-GUAR-001",
                policy_version=1,
                category=PolicyCategory.FINANCIAL_GUARANTEE.value,
                severity=Severity.CRITICAL.value,
                confidence=1.45,  # Invalid > 1.0
                explanation="Confidence out of bounds.",
                evidence_quote="This call is being recorded",
                speaker="agent",
                source_engine="ai_evaluator",
            )
        ]


def test_invariant_1_evidence_integrity(db, seeded_tenants):
    """Invariant 1: Every verified violation must contain valid evidence from original transcript."""
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV1-001",
            transcript="Agent: This call is being recorded for compliance. Terms and conditions apply.",
            process_sync=False,
        ),
        dispatch_async=False,
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_FabricatedQuoteProvider())
    db.refresh(conv)

    findings = AuditJobRepository.get_findings(db, tenant.id, conv.id)
    verified = [f for f in findings if f.verification_status == VerificationStatus.VERIFIED.value]
    rejected = [f for f in findings if f.verification_status == VerificationStatus.REJECTED.value]

    assert len(verified) == 0
    assert len(rejected) == 1
    assert rejected[0].verification_result is not None
    assert rejected[0].verification_result.evidence_matched is False
    assert conv.verified_violation_count == 0
    assert conv.unverified_finding_count == 1


def test_invariant_2_no_false_compliance_on_failure_or_incomplete(db, seeded_tenants):
    """Invariant 2: Failed or incomplete audits cannot be marked compliant."""
    tenant = seeded_tenants["alpha"]["tenant"]

    # Case A: LLM failure -> MUST NOT be compliant
    conv_fail, job_fail, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV2-FAIL",
            transcript="Agent: This call is being recorded for compliance.",
            process_sync=False,
        ),
        dispatch_async=False,
    )
    AuditPipelineService.execute_job(db, job_fail.id, ai_provider_override=_FailingLLMProvider())
    db.refresh(conv_fail)
    assert conv_fail.audit_status == AuditStatus.FAILED.value
    assert conv_fail.compliance_outcome != ComplianceOutcome.COMPLIANT.value
    assert conv_fail.compliance_outcome == ComplianceOutcome.FAILED.value

    # Case B: Incomplete / blank normalized transcript -> MUST NOT be compliant
    conv_inc, job_inc, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV2-INC",
            transcript="Agent: hello",
            process_sync=False,
        ),
        dispatch_async=False,
    )
    conv_inc.normalized_transcript = "   "
    db.commit()
    AuditPipelineService.execute_job(db, job_inc.id)
    db.refresh(conv_inc)
    assert conv_inc.audit_status == AuditStatus.INCOMPLETE.value
    assert conv_inc.compliance_outcome == ComplianceOutcome.INDETERMINATE.value


def test_invariant_3_idempotency(db, seeded_tenants):
    """Invariant 3: Duplicate submissions do not create duplicate logical audit results."""
    tenant = seeded_tenants["alpha"]["tenant"]
    req = ConversationIngestRequest(
        external_call_id="INV3-001",
        idempotency_key="idem-key-xyz-999",
        transcript="Agent: This call is being recorded for compliance. Terms and conditions apply.",
        process_sync=True,
    )
    c1, j1, rep1 = IngestionService.ingest_transcript(db, tenant.id, req, dispatch_async=False)
    c2, j2, rep2 = IngestionService.ingest_transcript(db, tenant.id, req, dispatch_async=False)

    assert rep1 is False
    assert rep2 is True
    assert c1.id == c2.id
    assert j1.id == j2.id

    all_convs = list(
        db.scalars(select(Conversation).where(Conversation.tenant_id == tenant.id, Conversation.idempotency_key == "idem-key-xyz-999")).all()
    )
    assert len(all_convs) == 1


def test_invariant_4_audit_traceability_and_immutability(db, seeded_tenants):
    """Invariant 4: Every completed audit has a complete append-only processing history."""
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, _, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV4-001",
            transcript="Agent: This call is being recorded for quality. Terms and conditions apply.",
            process_sync=True,
        ),
        dispatch_async=False,
    )
    trail = AuditJobRepository.get_audit_trail(db, tenant.id, conv.id)
    event_types = [e.event_type for e in trail]
    assert "CONVERSATION_INGESTED" in event_types
    assert "AUDIT_STARTED" in event_types
    assert "VERIFICATION_COMPLETED" in event_types
    assert "AUDIT_FINALIZED" in event_types

    # Verify append-only protection at ORM level
    trail[0].status = "tampered"
    with pytest.raises(ValueError, match="append-only"):
        db.commit()
    db.rollback()


def test_invariant_5_confidence_validity(db, seeded_tenants):
    """Invariant 5: Confidence must remain between 0 and 1."""
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV5-001",
            transcript="Agent: This call is being recorded for compliance.",
            process_sync=False,
        ),
        dispatch_async=False,
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_BadConfidenceProvider())
    findings = AuditJobRepository.get_findings(db, tenant.id, conv.id)
    assert len(findings) == 1
    assert findings[0].verification_status == VerificationStatus.REJECTED.value
    assert findings[0].verification_result.confidence_valid is False
    assert 0.0 <= findings[0].confidence <= 1.0


def test_invariant_6_policy_versioning(db, seeded_tenants):
    """Invariant 6: Every audit records the exact policy version used."""
    tenant = seeded_tenants["alpha"]["tenant"]
    policies = PolicyService.list_policies(db, tenant.id)
    guar_policy = next(p for p in policies if p.code == "FIN-GUAR-001")
    assert guar_policy.current_version == 1

    # Bump FIN-GUAR-001 to version 2
    updated = PolicyService.update_policy(
        db,
        tenant.id,
        guar_policy.id,
        PolicyUpdateRequest(description="Updated strict prohibition on guaranteed financial yields."),
    )
    assert updated.current_version == 2

    conv, _, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV6-001",
            transcript="Agent: This call is being recorded. You get a guaranteed return of 20%.",
            process_sync=True,
        ),
        dispatch_async=False,
    )
    assert "FIN-GUAR-001:v2" in (conv.policy_version_bundle or "")
    findings = AuditJobRepository.get_findings(db, tenant.id, conv.id)
    guar_findings = [f for f in findings if f.policy_code == "FIN-GUAR-001"]
    assert guar_findings
    assert guar_findings[0].policy_version == 2


def test_invariant_7_safe_failure(db, seeded_tenants):
    """Invariant 7: LLM failures must be explicitly represented."""
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(
            external_call_id="INV7-001",
            transcript="Agent: This call is being recorded for compliance.",
            process_sync=False,
        ),
        dispatch_async=False,
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_FailingLLMProvider())
    db.refresh(conv)
    db.refresh(job)

    assert job.status == JobStatus.FAILED.value
    assert job.error_code == "AI_EVALUATOR_ERROR"
    assert "503" in (job.error_message or "")
    assert conv.last_error is not None
    trail = AuditJobRepository.get_audit_trail(db, tenant.id, conv.id)
    assert any(e.event_type == "AI_EVALUATION_FAILED" for e in trail)


def test_invariant_8_concurrency_safety(session_factory, seeded_tenants):
    """Invariant 8: Concurrent processing cannot create conflicting final audit states."""
    tenant = seeded_tenants["alpha"]["tenant"]
    s0 = session_factory()
    try:
        conv, job, _ = IngestionService.ingest_transcript(
            db=s0,
            tenant_id=tenant.id,
            req=ConversationIngestRequest(
                external_call_id="INV8-CONC",
                transcript="Agent: This call is being recorded. Guaranteed return of 15%.",
                process_sync=False,
            ),
            dispatch_async=False,
        )
        job_id = job.id
        conv_id = conv.id
    finally:
        s0.close()

    def _worker(idx: int):
        s = session_factory()
        try:
            res = AuditPipelineService.execute_job(s, job_id, worker_id=f"worker-{idx}")
            return res is not None
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_worker, range(4)))

    # Exactly ONE worker claims and completes the job
    assert sum(1 for x in outcomes if x) == 1

    s_check = session_factory()
    try:
        final_conv = s_check.scalar(select(Conversation).where(Conversation.id == conv_id))
        assert final_conv.audit_status == AuditStatus.COMPLETED.value
        assert final_conv.compliance_outcome == ComplianceOutcome.FLAGGED.value
    finally:
        s_check.close()


def test_invariant_9_tenant_isolation(client, seeded_tenants):
    """Invariant 9: One tenant cannot access another tenant's records."""
    alpha_hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    beta_hdrs = {"Authorization": f"Bearer {seeded_tenants['beta']['admin_token']}"}

    create_resp = client.post(
        "/api/v1/conversations",
        headers=alpha_hdrs,
        json={
            "external_call_id": "ALPHA-SECRET-CALL",
            "transcript": "Agent: This call is being recorded for compliance.",
            "process_sync": True,
        },
    )
    assert create_resp.status_code == 201
    alpha_conv_id = create_resp.json()["conversation"]["id"]

    # Tenant Beta cannot see Tenant Alpha's conversation in list, detail, findings, trail, or reprocess
    list_beta = client.get("/api/v1/conversations", headers=beta_hdrs)
    assert list_beta.status_code == 200
    assert all(item["id"] != alpha_conv_id for item in list_beta.json()["items"])

    assert client.get(f"/api/v1/conversations/{alpha_conv_id}", headers=beta_hdrs).status_code == 404
    assert client.get(f"/api/v1/conversations/{alpha_conv_id}/findings", headers=beta_hdrs).status_code == 404
    assert client.get(f"/api/v1/conversations/{alpha_conv_id}/audit-trail", headers=beta_hdrs).status_code == 404
    assert client.post(f"/api/v1/conversations/{alpha_conv_id}/reprocess", headers=beta_hdrs).status_code == 404


def test_invariant_10_processing_recovery(session_factory, seeded_tenants, monkeypatch):
    """Invariant 10: Worker failures must not silently lose queued conversations."""
    from app.workers import tasks as worker_tasks

    tenant = seeded_tenants["alpha"]["tenant"]
    s0 = session_factory()
    try:
        conv, job, _ = IngestionService.ingest_transcript(
            db=s0,
            tenant_id=tenant.id,
            req=ConversationIngestRequest(
                external_call_id="INV10-REC",
                transcript="Agent: This call is being recorded. Please share your OTP.",
                process_sync=False,
            ),
            dispatch_async=False,
        )
        # Simulate worker crash mid-flight leaving job RUNNING older than threshold
        job.status = JobStatus.RUNNING.value
        job.attempt_count = 1
        job.started_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        s0.commit()
        conv_id = conv.id
        job_id = job.id
    finally:
        s0.close()

    monkeypatch.setattr(worker_tasks, "SessionLocal", session_factory)

    # Mock process_audit_job.delay to execute synchronously using session_factory
    def _sync_delay(jid: str):
        s = session_factory()
        try:
            AuditPipelineService.execute_job(s, uuid4() if not jid else __import__("uuid").UUID(jid), worker_id="recovery-worker")
        finally:
            s.close()

    monkeypatch.setattr(worker_tasks.process_audit_job, "delay", _sync_delay)

    rec_res = worker_tasks.recover_stale_jobs(queued_age_seconds=0, running_age_seconds=60)
    assert rec_res["requeued"] >= 1

    s_check = session_factory()
    try:
        final_conv = s_check.scalar(select(Conversation).where(Conversation.id == conv_id))
        final_job = s_check.scalar(select(AuditJob).where(AuditJob.id == job_id))
        assert final_job.status == JobStatus.COMPLETED.value
        assert final_conv.audit_status == AuditStatus.COMPLETED.value
        assert final_conv.compliance_outcome == ComplianceOutcome.FLAGGED.value
    finally:
        s_check.close()

"""Priority 1 + 8 regression tests: unresolved findings and unverifiable disclosures are never
reported as COMPLIANT."""

import itertools

import pytest
from sqlalchemy import select

from app.engines.contracts import CandidateFinding, EngineExecutionReport, VerifiedFindingRecord
from app.engines.verification_engine.engine import IndependentVerificationEngine
from app.models import AuditEvent
from app.models.enums import (
    AuditStatus,
    ComplianceOutcome,
    PolicyCategory,
    Severity,
    VerificationStatus,
)
from app.repositories import AuditJobRepository
from app.schemas.conversation import ConversationIngestRequest
from app.services.audit_pipeline import AuditPipelineService
from app.services.ingestion_service import IngestionService
from app.services.policy_service import PolicyService


def _record(status: str, **overrides) -> VerifiedFindingRecord:
    base = dict(
        candidate=CandidateFinding(
            policy_code="FIN-GUAR-001",
            policy_version=1,
            category=PolicyCategory.FINANCIAL_GUARANTEE.value,
            severity=Severity.CRITICAL.value,
            confidence=0.9,
            explanation="x",
            evidence_quote="q",
            speaker="agent",
            source_engine="ai_evaluator",
        ),
        evidence_matched=True,
        policy_ref_valid=True,
        timestamp_valid=True,
        confidence_valid=True,
        contradiction_detected=False,
        verification_status=status,
        rejection_reason=None if status == VerificationStatus.VERIFIED.value else "rejected",
    )
    base.update(overrides)
    return VerifiedFindingRecord(**base)


def _outcome(report, ok=True, text=True):
    return IndependentVerificationEngine.evaluate_outcome(report, ok, text)


# ----------------------------------------------------------------------------- unit: outcome logic
def test_only_rejected_findings_is_review_required_not_compliant():
    report = EngineExecutionReport(rejected_findings=[_record(VerificationStatus.REJECTED.value, evidence_matched=False)])
    d = _outcome(report)
    assert d.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value
    assert d.compliance_outcome != ComplianceOutcome.COMPLIANT.value
    assert "UNRESOLVED_REJECTED_FINDINGS" in d.reason_codes


def test_verified_violation_wins_but_unresolved_is_still_reported():
    report = EngineExecutionReport(
        verified_findings=[_record(VerificationStatus.VERIFIED.value)],
        rejected_findings=[_record(VerificationStatus.REJECTED.value)],
    )
    d = _outcome(report)
    assert d.compliance_outcome == ComplianceOutcome.FLAGGED.value
    assert set(d.reason_codes) >= {"VERIFIED_VIOLATIONS", "UNRESOLVED_REJECTED_FINDINGS"}


def test_clean_report_is_compliant_and_only_then():
    d = _outcome(EngineExecutionReport())
    assert (d.audit_status, d.compliance_outcome) == (AuditStatus.COMPLETED.value, ComplianceOutcome.COMPLIANT.value)


def test_verified_list_entry_failing_checks_is_not_trusted():
    """Defence in depth: a record in verified_findings with a failed check is unresolved."""
    bad = _record(VerificationStatus.VERIFIED.value, evidence_matched=False)
    d = _outcome(EngineExecutionReport(verified_findings=[bad]))
    assert d.compliance_outcome != ComplianceOutcome.COMPLIANT.value
    assert d.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value


def test_disclosure_unverifiable_is_indeterminate():
    d = _outcome(EngineExecutionReport(disclosure_unverifiable=True))
    assert d.compliance_outcome == ComplianceOutcome.INDETERMINATE.value
    assert d.audit_status == AuditStatus.INCOMPLETE.value


def test_compliant_is_unreachable_for_every_unsafe_combination():
    """Exhaustive: COMPLIANT only when no stage failed, text exists, nothing unresolved, and
    disclosures were verifiable."""
    for rejected, verified, unverifiable, stage_ok, ai_ok, text in itertools.product(
        (0, 1, 2), (0, 1), (False, True), (True, False), (True, False), (True, False)
    ):
        report = EngineExecutionReport(
            verified_findings=[_record(VerificationStatus.VERIFIED.value)] * verified,
            rejected_findings=[_record(VerificationStatus.REJECTED.value)] * rejected,
            disclosure_unverifiable=unverifiable,
            policy_engine_succeeded=stage_ok,
            ai_succeeded=ai_ok,
        )
        d = _outcome(report, ok=True, text=text)
        safe = stage_ok and ai_ok and text and rejected == 0 and verified == 0 and not unverifiable
        assert (d.compliance_outcome == ComplianceOutcome.COMPLIANT.value) == safe


def test_determine_final_outcome_wrapper_matches():
    report = EngineExecutionReport(rejected_findings=[_record(VerificationStatus.REJECTED.value)])
    assert IndependentVerificationEngine.determine_final_outcome(report, True, True) == (
        AuditStatus.COMPLETED.value,
        ComplianceOutcome.REVIEW_REQUIRED.value,
    )


# ----------------------------------------------------------------------------- pipeline level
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


def _ingest(db, tenant, transcript, call_id, **kw):
    return IngestionService.ingest_transcript(
        db=db,
        tenant_id=tenant.id,
        req=ConversationIngestRequest(external_call_id=call_id, transcript=transcript, process_sync=False, **kw),
        dispatch_async=False,
    )


def test_fabricated_evidence_cannot_produce_compliant_outcome(db, seeded_tenants):
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = _ingest(
        db, tenant, "Agent: This call is being recorded for compliance. Terms and conditions apply.", "NFC-1"
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_FabricatedQuoteProvider())
    db.refresh(conv)

    findings = AuditJobRepository.get_findings(db, tenant.id, conv.id)
    assert [f.verification_status for f in findings] == [VerificationStatus.REJECTED.value]
    assert conv.compliance_outcome == ComplianceOutcome.REVIEW_REQUIRED.value
    assert conv.compliance_outcome != ComplianceOutcome.COMPLIANT.value
    assert conv.verified_violation_count == 0  # distinction preserved ...
    assert conv.unverified_finding_count == 1  # ... from unresolved findings
    assert "UNRESOLVED_REJECTED_FINDINGS" in conv.outcome_reasons

    events = db.scalars(select(AuditEvent).where(AuditEvent.conversation_id == conv.id)).all()
    final = [e for e in events if e.event_type == "AUDIT_FINALIZED"][0]
    assert final.details["compliance_outcome"] == ComplianceOutcome.REVIEW_REQUIRED.value


def test_reprocess_without_fabrication_can_become_compliant(db, seeded_tenants):
    """The state is derived from the run, not sticky: a clean re-run is COMPLIANT again."""
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = _ingest(
        db, tenant, "Agent: This call is being recorded for compliance. Terms and conditions apply.", "NFC-2"
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_FabricatedQuoteProvider())
    IngestionService.enqueue_reprocess(db, tenant.id, conv, process_sync=True)
    db.refresh(conv)
    assert conv.compliance_outcome == ComplianceOutcome.COMPLIANT.value


# ----------------------------------------------------------------------------- Priority 8
@pytest.mark.parametrize(
    "transcript",
    [
        "Customer: Hello, I want to ask about my loan.\nCustomer: Please call me back tomorrow.",
        "Just some text with no speaker labels at all, nobody identified.",
        "Unknown: this call is being recorded for quality and compliance purposes.",
    ],
)
def test_no_identifiable_agent_speech_is_indeterminate_not_compliant(db, seeded_tenants, transcript):
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = _ingest(db, tenant, transcript, "NOAGENT")
    AuditPipelineService.execute_job(db, job.id)
    db.refresh(conv)
    assert conv.compliance_outcome == ComplianceOutcome.INDETERMINATE.value
    assert conv.audit_status == AuditStatus.INCOMPLETE.value
    assert "DISCLOSURE_UNVERIFIABLE" in conv.outcome_reasons


def test_customer_saying_recorded_does_not_satisfy_agent_disclosure(db, seeded_tenants):
    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = _ingest(
        db,
        tenant,
        "Agent: Hello, how can I help?\nCustomer: Is this call being recorded for quality purposes?",
        "CUST-REC",
    )
    AuditPipelineService.execute_job(db, job.id)
    db.refresh(conv)
    codes = {f.policy_code for f in AuditJobRepository.get_findings(db, tenant.id, conv.id)}
    assert "MAND-DISC-007" in codes
    assert conv.compliance_outcome == ComplianceOutcome.FLAGGED.value


def test_unverifiable_disclosure_not_applied_when_policy_disabled(db, seeded_tenants):
    """If no enabled policy requires agent disclosures there is nothing unverifiable."""
    tenant = seeded_tenants["alpha"]["tenant"]
    for pol in PolicyService.list_policies(db, tenant.id):
        if pol.code == "MAND-DISC-007":
            pol.enabled = False
            for v in pol.versions:
                v.enabled = False
    db.commit()
    conv, job, _ = _ingest(db, tenant, "Customer: Just a question about fees.", "NOAGENT-OFF")
    AuditPipelineService.execute_job(db, job.id)
    db.refresh(conv)
    assert conv.compliance_outcome == ComplianceOutcome.COMPLIANT.value


def test_analytics_never_counts_review_required_as_compliant(db, seeded_tenants):
    from app.services.analytics_service import AnalyticsService

    tenant = seeded_tenants["alpha"]["tenant"]
    conv, job, _ = _ingest(
        db, tenant, "Agent: This call is being recorded for compliance. Terms and conditions apply.", "AN-1"
    )
    AuditPipelineService.execute_job(db, job.id, ai_provider_override=_FabricatedQuoteProvider())
    ov = AnalyticsService.get_overview(db, tenant.id)
    assert ov.compliant_conversations == 0
    assert ov.review_required_conversations == 1
    assert ov.compliance_rate_pct == 0.0

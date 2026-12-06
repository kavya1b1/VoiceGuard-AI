"""End-to-end synchronous/worker audit execution pipeline with atomic concurrency control."""

from datetime import datetime, timezone
import time
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.engines.ai_evaluator import AIEvaluationService
from app.engines.contracts import CandidateFinding, SegmentRecord
from app.engines.policy_engine import DeterministicPolicyEngine
from app.engines.risk_engine import RiskScoringEngine
from app.engines.verification_engine import IndependentVerificationEngine
from app.models import (
    AuditFinding,
    AuditJob,
    Conversation,
    ProcessingMetric,
    TranscriptSegment,
    VerificationResult,
)
from app.models.enums import AuditStatus, ComplianceOutcome, JobStatus, VerificationStatus
from app.monitoring.metrics import (
    ACTIVE_AUDIT_JOBS,
    AUDIT_DURATION_SECONDS,
    AUDITS_COMPLETED,
    VERIFICATION_OUTCOMES,
    VIOLATIONS_DETECTED,
)
from app.repositories import AuditJobRepository
from app.services.policy_service import PolicyService
from app.services.transcription import AudioIngestionAndSTTService, TranscriptionError

logger = get_logger("voiceguard.pipeline")


class AuditPipelineService:
    """Executes transcription, policy checks, AI evaluation, verification, and risk scoring."""

    @staticmethod
    def execute_job(
        db: Session,
        job_id: UUID,
        worker_id: str = "worker-local",
        ai_provider_override: Any | None = None,
    ) -> AuditJob | None:
        settings = get_settings()

        job = AuditJobRepository.claim_job_for_execution(db, job_id, worker_id=worker_id)
        if job is None:
            logger.info("job_claim_skipped", job_id=str(job_id), worker_id=worker_id)
            return None

        ACTIVE_AUDIT_JOBS.inc()
        pipeline_t0 = time.perf_counter()

        try:
            conv = db.scalar(select(Conversation).where(Conversation.id == job.conversation_id))
            if conv is None:
                job.status = JobStatus.FAILED.value
                job.error_code = "CONVERSATION_NOT_FOUND"
                job.error_message = "Associated conversation record does not exist."
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
                return job

            conv_lock_version = conv.lock_version
            conv.audit_status = AuditStatus.PROCESSING.value
            db.flush()

            snapshots, version_bundle = PolicyService.get_active_snapshots(db, conv.tenant_id)
            job.policy_version_bundle = version_bundle
            job.evaluator_version = settings.effective_evaluator_version
            job.verifier_version = settings.verifier_version

            AuditJobRepository.append_event(
                db,
                tenant_id=conv.tenant_id,
                conversation_id=conv.id,
                audit_job_id=job.id,
                event_type="AUDIT_STARTED",
                status=JobStatus.RUNNING.value,
                policy_version_bundle=version_bundle,
                evaluator_version=settings.effective_evaluator_version,
                verifier_version=settings.verifier_version,
                retry_count=max(0, job.attempt_count - 1),
                details={"worker_id": worker_id},
            )
            db.commit()

            # Stage 1: Transcription (if audio without transcript)
            t_stt0 = time.perf_counter()
            transcription_ok = True
            transcription_err: str | None = None
            if not conv.normalized_transcript.strip() and conv.audio_file_path:
                try:
                    stt_res = AudioIngestionAndSTTService.transcribe_audio(
                        audio_path=conv.audio_file_path,
                        known_duration=conv.duration_seconds,
                    )
                    conv.raw_transcript = stt_res.raw_transcript
                    conv.normalized_transcript = stt_res.normalized_transcript
                    conv.duration_seconds = stt_res.duration_seconds or conv.duration_seconds
                    conv.transcription_provider = stt_res.provider
                    conv.transcription_simulated = stt_res.simulated
                    for seg in stt_res.segments:
                        db.add(
                            TranscriptSegment(
                                tenant_id=conv.tenant_id,
                                conversation_id=conv.id,
                                segment_index=seg.segment_index,
                                speaker=seg.speaker,
                                text=seg.text,
                                start_time=seg.start_time,
                                end_time=seg.end_time,
                                confidence=seg.confidence,
                            )
                        )
                    db.flush()
                except TranscriptionError as exc:
                    transcription_ok = False
                    transcription_err = str(exc)
            transcription_ms = round((time.perf_counter() - t_stt0) * 1000.0, 2)

            db_segments = list(
                db.scalars(
                    select(TranscriptSegment)
                    .where(TranscriptSegment.conversation_id == conv.id)
                    .order_by(TranscriptSegment.segment_index.asc())
                ).all()
            )
            seg_records = [
                SegmentRecord(
                    segment_index=s.segment_index,
                    speaker=s.speaker,
                    text=s.text,
                    start_time=s.start_time,
                    end_time=s.end_time,
                    confidence=s.confidence,
                )
                for s in db_segments
            ]

            if not transcription_ok:
                total_ms = round((time.perf_counter() - pipeline_t0) * 1000.0, 2)
                AuditPipelineService._finalize_failure(
                    db=db,
                    job=job,
                    conv=conv,
                    conv_lock_version=conv_lock_version,
                    version_bundle=version_bundle,
                    error_code="TRANSCRIPTION_FAILED",
                    error_message=transcription_err or "Transcription failed.",
                    transcription_ms=transcription_ms,
                    total_ms=total_ms,
                )
                return job

            # Stage 2: Deterministic Policy Engine
            t_pol0 = time.perf_counter()
            policy_ok = True
            policy_err: str | None = None
            det_candidates: list[CandidateFinding] = []
            try:
                det_candidates = DeterministicPolicyEngine().evaluate(
                    normalized_transcript=conv.normalized_transcript,
                    segments=seg_records,
                    policies=snapshots,
                )
            except Exception as exc:
                policy_ok = False
                policy_err = f"Policy engine failure: {exc}"
            policy_ms = round((time.perf_counter() - t_pol0) * 1000.0, 2)

            # Stage 3: AI Contextual Evaluation Engine
            t_ai0 = time.perf_counter()
            ai_ok = True
            ai_err: str | None = None
            ai_candidates: list[CandidateFinding] = []
            if conv.normalized_transcript.strip():
                try:
                    ai_candidates = AIEvaluationService(provider_override=ai_provider_override).evaluate(
                        normalized_transcript=conv.normalized_transcript,
                        segments=seg_records,
                        policies=snapshots,
                    )
                except Exception as exc:
                    ai_ok = False
                    ai_err = str(exc)
                    AuditJobRepository.append_event(
                        db,
                        tenant_id=conv.tenant_id,
                        conversation_id=conv.id,
                        audit_job_id=job.id,
                        event_type="AI_EVALUATION_FAILED",
                        status=AuditStatus.FAILED.value,
                        policy_version_bundle=version_bundle,
                        evaluator_version=settings.effective_evaluator_version,
                        verifier_version=settings.verifier_version,
                        error_message=ai_err,
                        retry_count=max(0, job.attempt_count - 1),
                    )
            ai_ms = round((time.perf_counter() - t_ai0) * 1000.0, 2)

            # Stage 4: Independent Verification Engine
            t_ver0 = time.perf_counter()
            verifier = IndependentVerificationEngine()
            report = verifier.verify(
                candidates=det_candidates + ai_candidates,
                normalized_transcript=conv.normalized_transcript,
                segments=seg_records,
                policies=snapshots,
                duration_seconds=conv.duration_seconds,
                ai_succeeded=ai_ok,
                ai_error=ai_err,
                policy_engine_succeeded=policy_ok,
                policy_engine_error=policy_err,
            )
            decision = verifier.evaluate_outcome(
                report=report,
                transcription_ok=transcription_ok,
                has_transcript_text=bool(conv.normalized_transcript.strip()),
            )
            audit_status = decision.audit_status
            compliance_outcome = decision.compliance_outcome
            outcome_reasons = list(decision.reason_codes)
            verification_ms = round((time.perf_counter() - t_ver0) * 1000.0, 2)

            # Stage 5: Deterministic Risk Scoring (strictly over verified findings)
            risk_assessment = RiskScoringEngine().score(report.verified_findings)
            total_ms = round((time.perf_counter() - pipeline_t0) * 1000.0, 2)

            # Replace findings for this conversation atomically under lock_version guard
            db.execute(delete(AuditFinding).where(AuditFinding.conversation_id == conv.id))
            db.flush()

            all_records = report.verified_findings + report.rejected_findings
            for rec in all_records:
                cand = rec.candidate
                finding = AuditFinding(
                    tenant_id=conv.tenant_id,
                    conversation_id=conv.id,
                    audit_job_id=job.id,
                    policy_id=cand.policy_id,
                    policy_version_id=cand.policy_version_id,
                    policy_code=cand.policy_code,
                    policy_version=cand.policy_version,
                    category=cand.category,
                    severity=cand.severity,
                    confidence=max(0.0, min(1.0, float(cand.confidence))) if rec.confidence_valid else 0.0,
                    explanation=cand.explanation,
                    evidence_quote=cand.evidence_quote,
                    speaker=cand.speaker,
                    timestamp_start=cand.timestamp_start,
                    timestamp_end=cand.timestamp_end,
                    source_engine=cand.source_engine,
                    verification_status=rec.verification_status,
                )
                db.add(finding)
                db.flush()

                db.add(
                    VerificationResult(
                        tenant_id=conv.tenant_id,
                        audit_job_id=job.id,
                        finding_id=finding.id,
                        evidence_matched=rec.evidence_matched,
                        policy_ref_valid=rec.policy_ref_valid,
                        timestamp_valid=rec.timestamp_valid,
                        confidence_valid=rec.confidence_valid,
                        contradiction_detected=rec.contradiction_detected,
                        verification_status=rec.verification_status,
                        rejection_reason=rec.rejection_reason,
                    )
                )

                VERIFICATION_OUTCOMES.labels(status=rec.verification_status).inc()
                if rec.verification_status == VerificationStatus.VERIFIED.value:
                    VIOLATIONS_DETECTED.labels(category=cand.category, severity=cand.severity).inc()

            now = datetime.now(timezone.utc)
            combined_error = ai_err or policy_err

            # Optimistic lock update on Conversation to prevent concurrent conflicting final state
            conv_upd = db.execute(
                update(Conversation)
                .where(Conversation.id == conv.id, Conversation.lock_version == conv_lock_version)
                .values(
                    audit_status=audit_status,
                    compliance_outcome=compliance_outcome,
                    risk_score=risk_assessment.risk_score,
                    violation_count=len(report.verified_findings),
                    verified_violation_count=len(report.verified_findings),
                    unverified_finding_count=len(report.rejected_findings),
                    highest_severity=risk_assessment.highest_severity,
                    policy_version_bundle=version_bundle,
                    evaluator_version=settings.effective_evaluator_version,
                    last_error=combined_error,
                    outcome_reasons=outcome_reasons,
                    transcription_provider=conv.transcription_provider,
                    transcription_simulated=conv.transcription_simulated,
                    audited_at=now,
                    updated_at=now,
                    lock_version=conv_lock_version + 1,
                )
            )
            if conv_upd.rowcount != 1:
                db.rollback()
                logger.warning("conversation_optimistic_lock_conflict", conversation_id=str(conv.id))
                return None

            # Processing finished unless a stage failed. INCOMPLETE/INDETERMINATE and
            # REVIEW_REQUIRED are legitimate terminal results of a *completed job*; marking them
            # FAILED would make them eligible for pointless re-claims.
            job.status = (
                JobStatus.FAILED.value
                if audit_status == AuditStatus.FAILED.value
                else JobStatus.COMPLETED.value
            )
            job.processing_duration_ms = total_ms
            job.error_code = "AI_EVALUATOR_ERROR" if not ai_ok else ("POLICY_ENGINE_ERROR" if not policy_ok else None)
            job.error_message = combined_error
            job.completed_at = now
            if combined_error:
                history = list(job.retry_history or [])
                history.append(
                    {
                        "attempt": job.attempt_count,
                        "error": combined_error,
                        "timestamp": now.isoformat(),
                    }
                )
                job.retry_history = history

            db.add(
                ProcessingMetric(
                    tenant_id=conv.tenant_id,
                    conversation_id=conv.id,
                    audit_job_id=job.id,
                    transcription_ms=transcription_ms,
                    policy_engine_ms=policy_ms,
                    ai_evaluator_ms=ai_ms,
                    verification_ms=verification_ms,
                    total_duration_ms=total_ms,
                    success=(audit_status != AuditStatus.FAILED.value),
                )
            )

            AuditJobRepository.append_event(
                db,
                tenant_id=conv.tenant_id,
                conversation_id=conv.id,
                audit_job_id=job.id,
                event_type="VERIFICATION_COMPLETED",
                status=audit_status,
                policy_version_bundle=version_bundle,
                evaluator_version=settings.effective_evaluator_version,
                verifier_version=settings.verifier_version,
                duration_ms=verification_ms,
                details={
                    "verified_count": len(report.verified_findings),
                    "rejected_count": len(report.rejected_findings),
                    "unresolved_count": len(report.rejected_findings),
                    "outcome_reasons": outcome_reasons,
                    "disclosure_unverifiable": report.disclosure_unverifiable,
                    "disclosure_unverifiable_reason": report.disclosure_unverifiable_reason,
                },
            )

            AuditJobRepository.append_event(
                db,
                tenant_id=conv.tenant_id,
                conversation_id=conv.id,
                audit_job_id=job.id,
                event_type="AUDIT_FINALIZED",
                status=compliance_outcome,
                policy_version_bundle=version_bundle,
                evaluator_version=settings.effective_evaluator_version,
                verifier_version=settings.verifier_version,
                duration_ms=total_ms,
                retry_count=max(0, job.attempt_count - 1),
                error_message=combined_error,
                details={
                    "audit_status": audit_status,
                    "compliance_outcome": compliance_outcome,
                    "outcome_reasons": outcome_reasons,
                    "risk_score": risk_assessment.risk_score,
                    "transcription_provider": conv.transcription_provider,
                    "transcription_simulated": conv.transcription_simulated,
                },
            )

            db.commit()
            AUDITS_COMPLETED.labels(
                audit_status=audit_status, compliance_outcome=compliance_outcome
            ).inc()
            AUDIT_DURATION_SECONDS.observe(total_ms / 1000.0)
            return job
        finally:
            ACTIVE_AUDIT_JOBS.dec()

    @staticmethod
    def _finalize_failure(
        db: Session,
        job: AuditJob,
        conv: Conversation,
        conv_lock_version: int,
        version_bundle: str,
        error_code: str,
        error_message: str,
        transcription_ms: float,
        total_ms: float,
    ) -> None:
        settings = get_settings()
        now = datetime.now(timezone.utc)
        db.execute(
            update(Conversation)
            .where(Conversation.id == conv.id, Conversation.lock_version == conv_lock_version)
            .values(
                audit_status=AuditStatus.FAILED.value,
                compliance_outcome=ComplianceOutcome.FAILED.value,
                outcome_reasons=[error_code],
                last_error=error_message,
                policy_version_bundle=version_bundle,
                evaluator_version=settings.effective_evaluator_version,
                updated_at=now,
                lock_version=conv_lock_version + 1,
            )
        )
        job.status = JobStatus.FAILED.value
        job.error_code = error_code
        job.error_message = error_message
        job.processing_duration_ms = total_ms
        job.completed_at = now

        db.add(
            ProcessingMetric(
                tenant_id=conv.tenant_id,
                conversation_id=conv.id,
                audit_job_id=job.id,
                transcription_ms=transcription_ms,
                policy_engine_ms=0.0,
                ai_evaluator_ms=0.0,
                verification_ms=0.0,
                total_duration_ms=total_ms,
                success=False,
            )
        )
        AuditJobRepository.append_event(
            db,
            tenant_id=conv.tenant_id,
            conversation_id=conv.id,
            audit_job_id=job.id,
            event_type="AUDIT_FAILED",
            status=AuditStatus.FAILED.value,
            policy_version_bundle=version_bundle,
            evaluator_version=settings.effective_evaluator_version,
            verifier_version=settings.verifier_version,
            duration_ms=total_ms,
            error_message=error_message,
            details={"error_code": error_code},
        )
        db.commit()
        AUDITS_COMPLETED.labels(
            audit_status=AuditStatus.FAILED.value,
            compliance_outcome=ComplianceOutcome.FAILED.value,
        ).inc()

"""Conversation ingestion service with idempotency, hashing, and async dispatch."""

from collections.abc import Callable
import io
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models import AuditJob, Conversation, TranscriptSegment
from app.models.enums import AuditStatus, ComplianceOutcome, IngestionSource, JobStatus
from app.monitoring.metrics import CONVERSATIONS_INGESTED
from app.repositories import AuditJobRepository, ConversationRepository
from app.schemas.conversation import ConversationIngestRequest
from app.services.audit_pipeline import AuditPipelineService
from app.core.exceptions import ConfigurationError, ValidationError
from app.services.job_dispatch import mark_dispatched
from app.services.transcription import (
    PROVIDER_CALLER_SUPPLIED,
    PROVIDER_TEXT_INPUT,
    AudioIngestionAndSTTService,
    StagedAudio,
    compute_sha256,
    normalize_transcript_and_segments,
    stt_available,
)

logger = get_logger("voiceguard.ingestion")


class IngestionService:
    """Ingests transcripts and audio recordings with strict idempotency."""

    @staticmethod
    def ingest_transcript(
        db: Session,
        tenant_id: UUID,
        req: ConversationIngestRequest,
        source: str = IngestionSource.REST_API.value,
        dispatch_async: bool = True,
    ) -> tuple[Conversation, AuditJob | None, bool]:
        if req.idempotency_key:
            existing = ConversationRepository.get_by_idempotency_key(
                db, tenant_id, req.idempotency_key
            )
            if existing is not None:
                latest_job = AuditJobRepository.get_latest_for_conversation(
                    db, tenant_id, existing.id
                )
                return existing, latest_job, True

        norm = normalize_transcript_and_segments(
            raw_transcript=req.transcript,
            input_segments=req.segments,
            duration_seconds=req.duration_seconds,
        )
        agent = ConversationRepository.get_or_create_agent(
            db, tenant_id, req.agent_id, req.agent_name
        )
        sha = compute_sha256(norm.raw_transcript.encode("utf-8"))

        conv = Conversation(
            tenant_id=tenant_id,
            agent_id=agent.id,
            external_call_id=req.external_call_id,
            idempotency_key=req.idempotency_key,
            source=source,
            raw_transcript=norm.raw_transcript,
            normalized_transcript=norm.normalized_transcript,
            language=req.language,
            duration_seconds=norm.duration_seconds,
            file_sha256=sha,
            metadata_json=req.metadata,
            is_synthetic=req.is_synthetic,
            transcription_provider=PROVIDER_TEXT_INPUT,
            transcription_simulated=False,
            audit_status=AuditStatus.PENDING.value,
            compliance_outcome=ComplianceOutcome.PENDING.value,
        )
        db.add(conv)

        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            if req.idempotency_key:
                existing = ConversationRepository.get_by_idempotency_key(
                    db, tenant_id, req.idempotency_key
                )
                if existing is not None:
                    latest_job = AuditJobRepository.get_latest_for_conversation(
                        db, tenant_id, existing.id
                    )
                    return existing, latest_job, True
            raise

        for seg in norm.segments:
            db.add(
                TranscriptSegment(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    segment_index=seg.segment_index,
                    speaker=seg.speaker,
                    text=seg.text,
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    confidence=seg.confidence,
                )
            )

        job = AuditJob(
            tenant_id=tenant_id,
            conversation_id=conv.id,
            status=JobStatus.QUEUED.value,
        )
        db.add(job)
        db.flush()

        AuditJobRepository.append_event(
            db,
            tenant_id=tenant_id,
            conversation_id=conv.id,
            audit_job_id=job.id,
            event_type="CONVERSATION_INGESTED",
            status=AuditStatus.PENDING.value,
            details={"source": source, "segment_count": len(norm.segments)},
        )
        db.commit()
        CONVERSATIONS_INGESTED.labels(source=source).inc()

        IngestionService._dispatch_job(
            db, job, process_sync=req.process_sync, dispatch_async=dispatch_async
        )
        db.refresh(conv)
        db.refresh(job)
        return conv, job, False

    @staticmethod
    def ingest_audio(
        db: Session,
        tenant_id: UUID,
        filename: str,
        content: bytes | None = None,
        agent_id: str = "voice-agent-default",
        external_call_id: str | None = None,
        idempotency_key: str | None = None,
        fallback_transcript: str | None = None,
        process_sync: bool = False,
        dispatch_async: bool = True,
        read_chunk: Callable[[int], bytes] | None = None,
    ) -> tuple[Conversation, AuditJob | None, bool]:
        """Ingest audio. Supply either `content` (bytes) or `read_chunk` (streaming reader)."""
        if idempotency_key:
            existing = ConversationRepository.get_by_idempotency_key(db, tenant_id, idempotency_key)
            if existing is not None:
                latest_job = AuditJobRepository.get_latest_for_conversation(
                    db, tenant_id, existing.id
                )
                return existing, latest_job, True

        raw_txt = fallback_transcript.strip() if fallback_transcript else ""
        if len(raw_txt) > get_settings().max_transcript_chars:
            raise ValidationError("fallback_transcript exceeds the maximum transcript length.")

        # Fail BEFORE touching storage when genuine transcription is impossible: no STT provider
        # and no caller-supplied transcript. The system never fabricates a transcript.
        if not raw_txt:
            ok, reason = stt_available()
            if not ok:
                if get_settings().whisper_provider == "openai_compatible":
                    raise ConfigurationError(reason)
                raise ValidationError(reason)

        if read_chunk is None:
            if content is None:
                raise ValidationError("No audio content supplied.")
            read_chunk = io.BytesIO(content).read

        staged: StagedAudio = AudioIngestionAndSTTService.stage_stream(
            tenant_id=str(tenant_id), filename=filename, read_chunk=read_chunk
        )
        try:
            agent = ConversationRepository.get_or_create_agent(db, tenant_id, agent_id)

            norm_txt = ""
            segments = []
            if raw_txt:
                norm_res = normalize_transcript_and_segments(
                    raw_txt,
                    duration_seconds=staged.duration_seconds,
                    provider=PROVIDER_CALLER_SUPPLIED,
                    simulated=True,
                    estimate_timestamps=False,
                )
                norm_txt = norm_res.normalized_transcript
                segments = norm_res.segments

            conv = Conversation(
                tenant_id=tenant_id,
                agent_id=agent.id,
                external_call_id=external_call_id,
                idempotency_key=idempotency_key,
                source=IngestionSource.AUDIO_UPLOAD.value,
                raw_transcript=raw_txt,
                normalized_transcript=norm_txt,
                language="en",
                duration_seconds=staged.duration_seconds,
                audio_file_path=staged.path,
                file_sha256=staged.sha256,
                # Provenance is finalised by the pipeline when STT actually runs; a supplied
                # transcript is recorded now as simulated (not recognised from the audio).
                transcription_provider=PROVIDER_CALLER_SUPPLIED if raw_txt else None,
                transcription_simulated=True if raw_txt else None,
                metadata_json={
                    "original_filename": Path(filename).name[:200],
                    "size_bytes": staged.size_bytes,
                    "detected_audio_type": staged.detected_type,
                },
                audit_status=AuditStatus.PENDING.value,
                compliance_outcome=ComplianceOutcome.PENDING.value,
            )
            db.add(conv)
            db.flush()

            for seg in segments:
                db.add(
                    TranscriptSegment(
                        tenant_id=tenant_id,
                        conversation_id=conv.id,
                        segment_index=seg.segment_index,
                        speaker=seg.speaker,
                        text=seg.text,
                        start_time=seg.start_time,
                        end_time=seg.end_time,
                        confidence=seg.confidence,
                    )
                )

            job = AuditJob(
                tenant_id=tenant_id,
                conversation_id=conv.id,
                status=JobStatus.QUEUED.value,
            )
            db.add(job)
            db.flush()

            AuditJobRepository.append_event(
                db,
                tenant_id=tenant_id,
                conversation_id=conv.id,
                audit_job_id=job.id,
                event_type="AUDIO_INGESTED",
                status=AuditStatus.PENDING.value,
                details={
                    "filename": Path(filename).name[:200],
                    "sha256": staged.sha256,
                    "size_bytes": staged.size_bytes,
                    "transcript_source": PROVIDER_CALLER_SUPPLIED if raw_txt else "stt_pending",
                },
            )
            db.commit()
        except BaseException:
            db.rollback()
            Path(staged.path).unlink(missing_ok=True)
            raise
        CONVERSATIONS_INGESTED.labels(source=IngestionSource.AUDIO_UPLOAD.value).inc()

        IngestionService._dispatch_job(
            db, job, process_sync=process_sync, dispatch_async=dispatch_async
        )
        db.refresh(conv)
        db.refresh(job)
        return conv, job, False

    @staticmethod
    def enqueue_reprocess(
        db: Session,
        tenant_id: UUID,
        conversation: Conversation,
        process_sync: bool = False,
    ) -> AuditJob:
        job = AuditJob(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            status=JobStatus.QUEUED.value,
        )
        db.add(job)
        conversation.audit_status = AuditStatus.PENDING.value
        conversation.compliance_outcome = ComplianceOutcome.PENDING.value
        db.flush()

        AuditJobRepository.append_event(
            db,
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            audit_job_id=job.id,
            event_type="REPROCESS_REQUESTED",
            status=AuditStatus.PENDING.value,
        )
        db.commit()

        IngestionService._dispatch_job(db, job, process_sync=process_sync, dispatch_async=True)
        db.refresh(job)
        return job

    @staticmethod
    def _dispatch_job(
        db: Session, job: AuditJob, process_sync: bool, dispatch_async: bool = True
    ) -> None:
        settings = get_settings()
        if process_sync and not settings.sync_processing_allowed:
            # Inline processing in the request thread is a DoS vector in production; fall
            # through to normal asynchronous dispatch instead.
            logger.info("sync_processing_disabled_dispatching_async", job_id=str(job.id))
            process_sync = False
        if process_sync:
            AuditPipelineService.execute_job(db, job.id, worker_id="sync-inline")
            return
        if not dispatch_async:
            return
        if settings.celery_task_always_eager:
            AuditPipelineService.execute_job(db, job.id, worker_id="sync-eager")
            return

        try:
            from app.workers.tasks import process_audit_job

            async_res = process_audit_job.delay(str(job.id))
            job.celery_task_id = async_res.id
            mark_dispatched(job)
            db.commit()
        except Exception as exc:
            # Broker unreachable: keep the job QUEUED with last_dispatched_at NULL so the
            # recovery sweep picks it up promptly. Never drop it or mark it compliant.
            logger.warning("celery_dispatch_fallback", job_id=str(job.id), error=str(exc))
            job.error_code = "BROKER_DISPATCH_DEFERRED"
            job.error_message = f"Broker unavailable at enqueue time; awaiting recovery sweep: {exc}"
            db.commit()

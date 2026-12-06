"""Conversation ingestion, inspection, findings, and audit-trail endpoints."""

from datetime import datetime
import math
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipal, enforce_rate_limit, get_current_principal, require_roles
from app.core.database import get_db
from app.core.exceptions import VoiceGuardError, to_http_exception
from app.models import Conversation
from app.models.enums import IngestionSource, UserRole
from app.repositories import AuditJobRepository, ConversationRepository
from app.schemas.audit import AuditEventResponse, AuditFindingResponse
from app.schemas.conversation import (
    ConversationDetailResponse,
    ConversationIngestRequest,
    ConversationSummaryResponse,
    IngestResponse,
    PaginatedConversationsResponse,
    TranscriptSegmentResponse,
)
from app.services.ingestion_service import IngestionService

router = APIRouter(
    prefix="/conversations",
    tags=["Conversations"],
    dependencies=[Depends(enforce_rate_limit)],
)


def _to_summary(conv: Conversation) -> ConversationSummaryResponse:
    return ConversationSummaryResponse(
        id=conv.id,
        tenant_id=conv.tenant_id,
        agent_id=conv.agent_id,
        external_agent_id=conv.agent.external_agent_id if conv.agent else None,
        external_call_id=conv.external_call_id,
        idempotency_key=conv.idempotency_key,
        source=conv.source,
        language=conv.language,
        duration_seconds=conv.duration_seconds,
        is_synthetic=conv.is_synthetic,
        transcription_provider=conv.transcription_provider,
        transcription_simulated=conv.transcription_simulated,
        outcome_reasons=list(conv.outcome_reasons or []),
        audit_status=conv.audit_status,
        compliance_outcome=conv.compliance_outcome,
        risk_score=conv.risk_score,
        violation_count=conv.violation_count,
        verified_violation_count=conv.verified_violation_count,
        unverified_finding_count=conv.unverified_finding_count,
        highest_severity=conv.highest_severity,
        policy_version_bundle=conv.policy_version_bundle,
        evaluator_version=conv.evaluator_version,
        last_error=conv.last_error,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        audited_at=conv.audited_at,
    )


@router.post("", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
def ingest_conversation(
    req: ConversationIngestRequest,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(
        require_roles(UserRole.ADMIN.value, UserRole.COMPLIANCE_OFFICER.value, UserRole.AUDITOR.value)
    ),
) -> IngestResponse:
    source = (
        IngestionSource.SYNTHETIC_DEMO.value
        if req.is_synthetic
        else IngestionSource.REST_API.value
    )
    conv, job, replayed = IngestionService.ingest_transcript(
        db=db,
        tenant_id=principal.tenant_id,
        req=req,
        source=source,
    )
    return IngestResponse(
        conversation=_to_summary(conv),
        job_id=job.id if job else None,
        idempotent_replay=replayed,
        message="Idempotent replay returned existing conversation." if replayed else "Conversation ingested and queued for audit.",
    )


@router.post("/audio", response_model=IngestResponse, status_code=status.HTTP_201_CREATED)
def ingest_audio_conversation(
    file: UploadFile = File(...),
    agent_id: str = Form(default="voice-agent-default", max_length=120),
    external_call_id: str | None = Form(default=None, max_length=150),
    idempotency_key: str | None = Form(default=None, max_length=200),
    fallback_transcript: str | None = Form(default=None),
    process_sync: bool = Form(default=False),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(
        require_roles(UserRole.ADMIN.value, UserRole.COMPLIANCE_OFFICER.value, UserRole.AUDITOR.value)
    ),
) -> IngestResponse:
    # Sync endpoint (runs in the threadpool): the upload is copied to disk in bounded chunks with
    # the size limit enforced while streaming; the file is never read into memory whole. The
    # request body itself is size-capped earlier by RequestBodyLimitMiddleware.
    try:
        conv, job, replayed = IngestionService.ingest_audio(
            db=db,
            tenant_id=principal.tenant_id,
            filename=file.filename or "recording.wav",
            read_chunk=file.file.read,
            agent_id=agent_id,
            external_call_id=external_call_id,
            idempotency_key=idempotency_key,
            fallback_transcript=fallback_transcript,
            process_sync=process_sync,
        )
    except VoiceGuardError as exc:
        raise to_http_exception(exc) from exc

    return IngestResponse(
        conversation=_to_summary(conv),
        job_id=job.id if job else None,
        idempotent_replay=replayed,
        message="Idempotent replay returned existing conversation." if replayed else "Audio uploaded and queued for transcription & audit.",
    )


@router.get("", response_model=PaginatedConversationsResponse)
def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    outcome: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> PaginatedConversationsResponse:
    items, total = ConversationRepository.list_conversations(
        db=db,
        tenant_id=principal.tenant_id,
        page=page,
        page_size=page_size,
        search=search,
        severity=severity,
        category=category,
        status=status_filter,
        outcome=outcome,
        date_from=date_from,
        date_to=date_to,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return PaginatedConversationsResponse(
        items=[_to_summary(c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> ConversationDetailResponse:
    conv = ConversationRepository.get_by_id(db, principal.tenant_id, conversation_id)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    summary = _to_summary(conv)
    return ConversationDetailResponse(
        **summary.model_dump(),
        raw_transcript=conv.raw_transcript,
        normalized_transcript=conv.normalized_transcript,
        file_sha256=conv.file_sha256,
        metadata_json=conv.metadata_json,
        segments=[TranscriptSegmentResponse.model_validate(s) for s in conv.segments],
    )


@router.get("/{conversation_id}/findings", response_model=list[AuditFindingResponse])
def get_conversation_findings(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> list[AuditFindingResponse]:
    conv = ConversationRepository.get_by_id(db, principal.tenant_id, conversation_id)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    findings = AuditJobRepository.get_findings(db, principal.tenant_id, conversation_id)
    return [AuditFindingResponse.model_validate(f) for f in findings]


@router.get("/{conversation_id}/audit-trail", response_model=list[AuditEventResponse])
def get_conversation_audit_trail(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(get_current_principal),
) -> list[AuditEventResponse]:
    conv = ConversationRepository.get_by_id(db, principal.tenant_id, conversation_id)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    events = AuditJobRepository.get_audit_trail(db, principal.tenant_id, conversation_id)
    return [AuditEventResponse.model_validate(e) for e in events]


@router.post("/{conversation_id}/reprocess", response_model=IngestResponse)
def reprocess_conversation(
    conversation_id: UUID,
    process_sync: bool = Query(default=False),
    db: Session = Depends(get_db),
    principal: CurrentPrincipal = Depends(
        require_roles(UserRole.ADMIN.value, UserRole.COMPLIANCE_OFFICER.value, UserRole.AUDITOR.value)
    ),
) -> IngestResponse:
    conv = ConversationRepository.get_by_id(db, principal.tenant_id, conversation_id)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    job = IngestionService.enqueue_reprocess(
        db=db,
        tenant_id=principal.tenant_id,
        conversation=conv,
        process_sync=process_sync,
    )
    db.refresh(conv)
    return IngestResponse(
        conversation=_to_summary(conv),
        job_id=job.id,
        idempotent_replay=False,
        message="Conversation queued for reprocessing.",
    )

"""Audit findings, verification, and immutable audit trail schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class VerificationResultResponse(BaseModel):
    id: UUID
    evidence_matched: bool
    policy_ref_valid: bool
    timestamp_valid: bool
    confidence_valid: bool
    contradiction_detected: bool
    verification_status: str
    rejection_reason: str | None
    verified_at: datetime

    model_config = {"from_attributes": True}


class AuditFindingResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    audit_job_id: UUID
    policy_id: UUID | None
    policy_version_id: UUID | None
    policy_code: str
    policy_version: int
    category: str
    severity: str
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    evidence_quote: str
    speaker: str
    timestamp_start: float | None
    timestamp_end: float | None
    source_engine: str
    verification_status: str
    created_at: datetime
    verification_result: VerificationResultResponse | None = None

    model_config = {"from_attributes": True}


class AuditEventResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    conversation_id: UUID
    audit_job_id: UUID | None
    event_type: str
    status: str
    policy_version_bundle: str | None
    evaluator_version: str | None
    verifier_version: str | None
    duration_ms: float | None
    retry_count: int
    error_message: str | None
    details: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditJobResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    celery_task_id: str | None
    status: str
    attempt_count: int
    max_attempts: int
    worker_id: str | None
    policy_version_bundle: str | None
    evaluator_version: str | None
    verifier_version: str | None
    processing_duration_ms: float | None
    error_code: str | None
    error_message: str | None
    retry_history: list[dict[str, Any]]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class PaginatedAuditEventsResponse(BaseModel):
    items: list[AuditEventResponse]
    total: int
    page: int
    page_size: int
    total_pages: int

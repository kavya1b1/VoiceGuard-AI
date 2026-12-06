"""Conversation ingestion and transcript schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class TranscriptSegmentInput(BaseModel):
    speaker: str = Field(default="unknown", min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=20_000)
    start_time: float | None = Field(default=None, ge=0.0)
    end_time: float | None = Field(default=None, ge=0.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_times(self) -> "TranscriptSegmentInput":
        if self.start_time is not None and self.end_time is not None and self.end_time < self.start_time:
            raise ValueError("end_time must be >= start_time")
        return self


class ConversationIngestRequest(BaseModel):
    external_call_id: str | None = Field(default=None, max_length=150)
    agent_id: str = Field(default="voice-agent-default", min_length=1, max_length=120)
    agent_name: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=200)
    language: str = Field(default="en", min_length=2, max_length=20)
    duration_seconds: float | None = Field(default=None, ge=0.0)
    transcript: str | None = Field(default=None, max_length=250_000)
    segments: list[TranscriptSegmentInput] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    is_synthetic: bool = False
    process_sync: bool = False

    @model_validator(mode="after")
    def require_transcript_or_segments(self) -> "ConversationIngestRequest":
        has_text = bool(self.transcript and self.transcript.strip())
        has_segments = bool(self.segments and len(self.segments) > 0)
        if not has_text and not has_segments:
            raise ValueError("Either non-empty 'transcript' or 'segments' must be provided.")
        return self


class TranscriptSegmentResponse(BaseModel):
    id: UUID
    segment_index: int
    speaker: str
    text: str
    start_time: float | None
    end_time: float | None
    confidence: float | None

    model_config = {"from_attributes": True}


class ConversationSummaryResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    agent_id: UUID | None
    external_agent_id: str | None = None
    external_call_id: str | None
    idempotency_key: str | None
    source: str
    language: str
    duration_seconds: float | None
    is_synthetic: bool
    transcription_provider: str | None = None
    transcription_simulated: bool | None = None
    outcome_reasons: list[str] = []
    audit_status: str
    compliance_outcome: str
    risk_score: float
    violation_count: int
    verified_violation_count: int
    unverified_finding_count: int
    highest_severity: str | None
    policy_version_bundle: str | None
    evaluator_version: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    audited_at: datetime | None

    model_config = {"from_attributes": True}


class ConversationDetailResponse(ConversationSummaryResponse):
    raw_transcript: str
    normalized_transcript: str
    file_sha256: str | None
    metadata_json: dict[str, Any]
    segments: list[TranscriptSegmentResponse] = []


class PaginatedConversationsResponse(BaseModel):
    items: list[ConversationSummaryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class IngestResponse(BaseModel):
    conversation: ConversationSummaryResponse
    job_id: UUID | None
    idempotent_replay: bool = False
    message: str

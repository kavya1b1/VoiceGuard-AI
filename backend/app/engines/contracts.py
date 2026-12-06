"""Shared internal data contracts across processing engines."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass(frozen=True)
class PolicySnapshot:
    policy_id: UUID
    policy_version_id: UUID
    version: int
    code: str
    name: str
    description: str
    category: str
    severity: str
    detection_method: str
    rule_config: dict[str, Any]
    criticality_weight: float
    enabled: bool


@dataclass(frozen=True)
class SegmentRecord:
    segment_index: int
    speaker: str
    text: str
    start_time: float | None = None
    end_time: float | None = None
    confidence: float | None = None


@dataclass
class CandidateFinding:
    policy_code: str
    policy_version: int
    category: str
    severity: str
    confidence: float
    explanation: str
    evidence_quote: str
    speaker: str
    timestamp_start: float | None = None
    timestamp_end: float | None = None
    source_engine: str = "deterministic"
    policy_id: UUID | None = None
    policy_version_id: UUID | None = None
    criticality_weight: float = 1.0


@dataclass
class VerifiedFindingRecord:
    candidate: CandidateFinding
    evidence_matched: bool
    policy_ref_valid: bool
    timestamp_valid: bool
    confidence_valid: bool
    contradiction_detected: bool
    verification_status: str  # "verified" | "rejected" | "unverified"
    rejection_reason: str | None = None


@dataclass
class EngineExecutionReport:
    verified_findings: list[VerifiedFindingRecord] = field(default_factory=list)
    rejected_findings: list[VerifiedFindingRecord] = field(default_factory=list)
    ai_succeeded: bool = True
    ai_error: str | None = None
    policy_engine_succeeded: bool = True
    policy_engine_error: str | None = None
    # True when an enabled policy requires agent disclosures but no agent-attributed speech
    # exists in the transcript, so the requirement can neither be satisfied nor violated.
    disclosure_unverifiable: bool = False
    disclosure_unverifiable_reason: str | None = None


@dataclass(frozen=True)
class OutcomeDecision:
    """Final audit decision plus machine-readable reasons (never silently compliant)."""

    audit_status: str
    compliance_outcome: str
    reason_codes: tuple[str, ...] = ()

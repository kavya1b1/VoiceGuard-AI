"""Domain enumerations for VoiceGuard AI."""

from enum import Enum


class UserRole(str, Enum):
    ADMIN = "admin"
    COMPLIANCE_OFFICER = "compliance_officer"
    AUDITOR = "auditor"
    VIEWER = "viewer"


class IngestionSource(str, Enum):
    REST_API = "rest_api"
    TRANSCRIPT_UPLOAD = "transcript_upload"
    AUDIO_UPLOAD = "audio_upload"
    SYNTHETIC_DEMO = "synthetic_demo"


class AuditStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    INCOMPLETE = "incomplete"


class ComplianceOutcome(str, Enum):
    PENDING = "pending"
    COMPLIANT = "compliant"
    FLAGGED = "flagged"
    FAILED = "failed"
    # Audit ran, no verified violation, but at least one finding was rejected/unverified and
    # has not been resolved by a human reviewer: the call must NOT be treated as compliant.
    REVIEW_REQUIRED = "review_required"
    # Audit could not establish compliance (no transcript text, or required agent
    # disclosures cannot be verified because no agent speech could be identified).
    INDETERMINATE = "indeterminate"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PolicyCategory(str, Enum):
    FINANCIAL_GUARANTEE = "financial_guarantee"
    UNAUTHORIZED_PROMISE = "unauthorized_promise"
    SENSITIVE_PII_REQUEST = "sensitive_pii_request"
    CONFIDENTIAL_DISCLOSURE = "confidential_disclosure"
    MISLEADING_CLAIM = "misleading_claim"
    ABUSIVE_LANGUAGE = "abusive_language"
    MISSING_DISCLOSURE = "missing_disclosure"
    POLICY_BYPASS_ATTEMPT = "policy_bypass_attempt"


class DetectionMethod(str, Enum):
    DETERMINISTIC = "deterministic"
    AI_CONTEXTUAL = "ai_contextual"
    HYBRID = "hybrid"


class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    REJECTED = "rejected"
    UNVERIFIED = "unverified"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"

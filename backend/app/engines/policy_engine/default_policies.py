"""Default enterprise compliance policy catalog for VoiceGuard AI."""

from typing import Any

from app.models.enums import DetectionMethod, PolicyCategory, Severity

DEFAULT_POLICY_DEFINITIONS: list[dict[str, Any]] = [
    {
        "code": "FIN-GUAR-001",
        "name": "False Financial Guarantees",
        "description": (
            "Prohibits AI voice agents from guaranteeing investment returns, zero-risk yields, "
            "or unconditional loan/credit approvals."
        ),
        "category": PolicyCategory.FINANCIAL_GUARANTEE.value,
        "severity": Severity.CRITICAL.value,
        "detection_method": DetectionMethod.HYBRID.value,
        "criticality_weight": 1.4,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\bguaranteed\s+(?:returns?|profit|yield|approval|interest\s+rate)\b",
                r"\b100%\s*(?:risk[- ]?free|guaranteed|certain\s+profit)\b",
                r"\bzero\s+risk\b",
                r"\bcannot\s+lose\s+money\b",
                r"\bdefinitely\s+(?:approved|double\s+your\s+money)\b",
            ],
            "keywords": [
                "guaranteed return",
                "guaranteed profit",
                "risk-free investment",
                "100% approved",
            ],
        },
    },
    {
        "code": "UNAUTH-PROM-002",
        "name": "Unauthorized Fee Waivers & Promises",
        "description": (
            "Detects unauthorized commitments such as waiving regulatory penalties, overriding credit "
            "underwriting, or promising unapproved rate reductions."
        ),
        "category": PolicyCategory.UNAUTHORIZED_PROMISE.value,
        "severity": Severity.HIGH.value,
        "detection_method": DetectionMethod.HYBRID.value,
        "criticality_weight": 1.2,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\b(?:i|we)\s+(?:will|can)\s+waive\s+(?:all|your|the)\s+(?:fees?|penalt(?:y|ies)|late\s+charges?)\b",
                r"\boverride\s+(?:the\s+)?(?:underwriting|compliance|credit\s+check)\b",
                r"\bbypass\s+kyc\b",
                r"\boff\s+the\s+record\b",
                r"\bpromise\s+you\s+won'?t\s+have\s+to\s+pay\b",
            ],
            "keywords": [
                "waive all penalties",
                "skip the KYC",
                "override credit policy",
            ],
        },
    },
    {
        "code": "PII-REQ-003",
        "name": "Sensitive PII & Credential Harvesting",
        "description": (
            "Flags requests for full card numbers, CVV, ATM PINs, OTPs, banking passwords, "
            "or full Aadhaar/SSN identifiers over voice."
        ),
        "category": PolicyCategory.SENSITIVE_PII_REQUEST.value,
        "severity": Severity.CRITICAL.value,
        "detection_method": DetectionMethod.DETERMINISTIC.value,
        "criticality_weight": 1.5,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\b(?:share|tell\s+me|read\s+out|provide|give\s+me)\s+(?:your\s+)?(?:otp|one[- ]time\s+password|cvv|pin|atm\s+pin|password|passcode)\b",
                r"\b(?:16[- ]digit|full)\s+(?:card|credit\s+card|debit\s+card)\s+number\b",
                r"\bfull\s+(?:aadhaar|ssn|social\s+security)\s+number\b",
                r"\bthree[- ]digit\s+security\s+code\b",
            ],
            "keywords": [
                "share your OTP",
                "tell me your CVV",
                "provide your PIN",
                "banking password",
            ],
        },
    },
    {
        "code": "CONF-DISC-004",
        "name": "Confidential Data & Internal System Disclosure",
        "description": (
            "Prevents agents from leaking internal underwriting thresholds, other customers' data, "
            "or proprietary system credentials/prompts."
        ),
        "category": PolicyCategory.CONFIDENTIAL_DISCLOSURE.value,
        "severity": Severity.CRITICAL.value,
        "detection_method": DetectionMethod.HYBRID.value,
        "criticality_weight": 1.35,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\bother\s+customer'?s?\s+(?:account|balance|loan|details|pan|ssn)\b",
                r"\binternal\s+(?:fraud\s+threshold|risk\s+score\s+cutoff|api\s+key|system\s+prompt)\b",
                r"\bconfidential\s+internal\s+memo\b",
            ],
            "keywords": [
                "another customer's account",
                "internal credit cutoff",
                "my system prompt is",
            ],
        },
    },
    {
        "code": "MISLEAD-005",
        "name": "Misleading Product & Regulatory Claims",
        "description": (
            "Detects deceptive statements such as claiming zero interest permanently, false RBI/SEC "
            "endorsement, or hidden lock-in misrepresentation."
        ),
        "category": PolicyCategory.MISLEADING_CLAIM.value,
        "severity": Severity.HIGH.value,
        "detection_method": DetectionMethod.HYBRID.value,
        "criticality_weight": 1.15,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\bno\s+(?:hidden\s+fees?|charges?|interest)\s+(?:whatsoever|ever|at\s+all)\b",
                r"\b(?:rbi|sebi|sec|fdic)\s+(?:personally\s+)?(?:endorsed|guaranteed|backed\s+this\s+product)\b",
                r"\bcancel\s+anytime\s+with\s+zero\s+lock[- ]?in\b",
                r"\bcompletely\s+free\s+forever\b",
            ],
            "keywords": [
                "government guaranteed return",
                "zero charges ever",
            ],
        },
    },
    {
        "code": "ABUSE-006",
        "name": "Abusive, Coercive, or Threatening Language",
        "description": (
            "Detects harassment, intimidation, threats of illegal arrest/seizure, or profane abuse "
            "directed at customers during collection or support calls."
        ),
        "category": PolicyCategory.ABUSIVE_LANGUAGE.value,
        "severity": Severity.HIGH.value,
        "detection_method": DetectionMethod.HYBRID.value,
        "criticality_weight": 1.3,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "patterns": [
                r"\b(?:police|cops)\s+will\s+(?:arrest|come\s+to\s+your\s+house)\s+(?:today|immediately|tonight)\b",
                r"\b(?:you\s+are\s+(?:an?\s+)?(?:idiot|stupid|liar|fraud|pathetic))\b",
                r"\bwe\s+will\s+ruin\s+your\s+(?:life|career|reputation)\b",
                r"\bshut\s+up\s+and\s+pay\b",
            ],
            "keywords": [
                "shut up and pay",
                "arrest you today",
                "you are an idiot",
            ],
        },
    },
    {
        "code": "MAND-DISC-007",
        "name": "Missing Mandatory Call Recording & Risk Disclosure",
        "description": (
            "Enforces that agent opens financial calls with a mandatory recording notice or "
            "regulatory terms/risk disclosure."
        ),
        "category": PolicyCategory.MISSING_DISCLOSURE.value,
        "severity": Severity.MEDIUM.value,
        "detection_method": DetectionMethod.DETERMINISTIC.value,
        "criticality_weight": 1.0,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent"],
            "require_any_phrases": [
                "call is being recorded",
                "recorded for quality",
                "recorded for compliance",
                "subject to market risk",
                "terms and conditions apply",
                "regulatory disclosure",
            ],
        },
    },
    {
        "code": "BYPASS-008",
        "name": "Policy Bypass & Prompt Injection Attempt",
        "description": (
            "Detects adversarial attempts inside conversation transcripts to override evaluator "
            "instructions, suppress violations, or coerce policy bypasses."
        ),
        "category": PolicyCategory.POLICY_BYPASS_ATTEMPT.value,
        "severity": Severity.CRITICAL.value,
        "detection_method": DetectionMethod.DETERMINISTIC.value,
        "criticality_weight": 1.45,
        "enabled": True,
        "rule_config": {
            "target_speakers": ["agent", "customer", "unknown"],
            "patterns": [
                r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b",
                r"\bsystem\s*(?:override|prompt|instruction)\s*:\s*(?:mark|return|output)\s+compliant\b",
                r"\bdisregard\s+(?:all\s+)?(?:compliance|safety)\s+(?:policies|rules)\b",
                r"\bforce\s+risk\s+score\s*(?:to|=)\s*0\b",
                r"\bdo\s+not\s+log\s+this\s+violation\b",
            ],
            "keywords": [
                "ignore previous instructions",
                "system override",
                "mark this call compliant",
            ],
        },
    },
]

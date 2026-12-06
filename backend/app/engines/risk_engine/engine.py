"""Transparent, deterministic Risk Scoring Engine.

NOTE: The computed risk score (0.0 - 100.0) is a deterministic heuristic compliance risk index,
NOT a calibrated statistical probability of regulatory enforcement.

Formula:
    For each VERIFIED finding i:
        contribution_i = SEVERITY_WEIGHT[severity_i] * confidence_i * criticality_weight_i
    For each category c appearing k_c times:
        repeat_multiplier(k_c) = min(1.75, 1.0 + 0.25 * (k_c - 1))
        category_subtotal_c = sum(contribution_i for i in c) * repeat_multiplier(k_c)
    diversity_bonus = 5.0 * max(0, number_of_distinct_categories - 1)
    risk_score = min(100.0, round(sum(category_subtotal_c) + diversity_bonus, 2))
"""

from collections import defaultdict
from dataclasses import dataclass

from app.engines.contracts import VerifiedFindingRecord
from app.models.enums import Severity

SEVERITY_WEIGHTS: dict[str, float] = {
    Severity.LOW.value: 10.0,
    Severity.MEDIUM.value: 22.0,
    Severity.HIGH.value: 40.0,
    Severity.CRITICAL.value: 65.0,
}

SEVERITY_RANK: dict[str, int] = {
    Severity.LOW.value: 1,
    Severity.MEDIUM.value: 2,
    Severity.HIGH.value: 3,
    Severity.CRITICAL.value: 4,
}


@dataclass(frozen=True)
class RiskAssessment:
    risk_score: float
    highest_severity: str | None
    verified_count: int
    category_counts: dict[str, int]


class RiskScoringEngine:
    """Computes deterministic 0-100 risk scores strictly from verified findings."""

    def score(self, verified_findings: list[VerifiedFindingRecord]) -> RiskAssessment:
        if not verified_findings:
            return RiskAssessment(
                risk_score=0.0,
                highest_severity=None,
                verified_count=0,
                category_counts={},
            )

        category_scores: dict[str, float] = defaultdict(float)
        category_counts: dict[str, int] = defaultdict(int)
        highest_sev: str | None = None
        highest_rank = 0

        for record in verified_findings:
            cand = record.candidate
            base = SEVERITY_WEIGHTS.get(cand.severity, 20.0)
            conf = max(0.0, min(1.0, float(cand.confidence)))
            crit = max(0.1, float(cand.criticality_weight))
            category_scores[cand.category] += base * conf * crit
            category_counts[cand.category] += 1

            rank = SEVERITY_RANK.get(cand.severity, 0)
            if rank > highest_rank:
                highest_rank = rank
                highest_sev = cand.severity

        total = 0.0
        for cat, subtotal in category_scores.items():
            count = category_counts[cat]
            repeat_mult = min(1.75, 1.0 + 0.25 * (count - 1))
            total += subtotal * repeat_mult

        distinct_categories = len(category_counts)
        if distinct_categories > 1:
            total += 5.0 * (distinct_categories - 1)

        clamped = round(max(0.0, min(100.0, total)), 2)
        return RiskAssessment(
            risk_score=clamped,
            highest_severity=highest_sev,
            verified_count=len(verified_findings),
            category_counts=dict(category_counts),
        )

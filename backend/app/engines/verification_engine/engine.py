"""Independent Verification Engine enforcing evidence integrity and safe failure invariants."""

import math
import re

from app.engines.contracts import (
    CandidateFinding,
    EngineExecutionReport,
    OutcomeDecision,
    PolicySnapshot,
    SegmentRecord,
    VerifiedFindingRecord,
)
from app.models.enums import (
    AuditStatus,
    ComplianceOutcome,
    PolicyCategory,
    Severity,
    VerificationStatus,
)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


class IndependentVerificationEngine:
    """Validates every candidate finding independently against ground-truth transcript & policies."""

    def verify(
        self,
        candidates: list[CandidateFinding],
        normalized_transcript: str,
        segments: list[SegmentRecord],
        policies: list[PolicySnapshot],
        duration_seconds: float | None = None,
        ai_succeeded: bool = True,
        ai_error: str | None = None,
        policy_engine_succeeded: bool = True,
        policy_engine_error: str | None = None,
    ) -> EngineExecutionReport:
        norm_transcript = _normalize_ws(normalized_transcript)
        policy_by_code = {p.code: p for p in policies}

        verified: list[VerifiedFindingRecord] = []
        rejected: list[VerifiedFindingRecord] = []
        seen_verified_keys: set[tuple[str, str]] = set()

        # Sort deterministic findings before AI findings so deduplication retains deterministic provenance
        ordered_candidates = sorted(
            candidates,
            key=lambda c: (0 if c.source_engine == "deterministic" else 1, -c.confidence),
        )

        for cand in ordered_candidates:
            reasons: list[str] = []

            # 1. Confidence validity
            confidence_valid = (
                isinstance(cand.confidence, (int, float))
                and not math.isnan(cand.confidence)
                and not math.isinf(cand.confidence)
                and 0.0 <= float(cand.confidence) <= 1.0
            )
            if not confidence_valid:
                reasons.append(f"Confidence {cand.confidence!r} out of valid [0.0, 1.0] bounds.")

            # 2. Policy reference validity
            policy = policy_by_code.get(cand.policy_code)
            policy_ref_valid = policy is not None and policy.category == cand.category
            if policy is None:
                reasons.append(f"Unknown policy_code '{cand.policy_code}'.")
            elif policy.category != cand.category:
                reasons.append(
                    f"Policy category mismatch: candidate='{cand.category}', policy='{policy.category}'."
                )
            else:
                cand.policy_id = policy.policy_id
                cand.policy_version_id = policy.policy_version_id
                cand.policy_version = policy.version
                cand.criticality_weight = policy.criticality_weight

            # 3. Evidence integrity against original transcript
            norm_quote = _normalize_ws(cand.evidence_quote)
            evidence_matched = False
            matched_segments: list[SegmentRecord] = []

            if len(norm_quote) >= 4 and norm_transcript:
                if norm_quote in norm_transcript:
                    evidence_matched = True
                for seg in segments:
                    if norm_quote in _normalize_ws(seg.text):
                        evidence_matched = True
                        matched_segments.append(seg)

            if not evidence_matched:
                reasons.append("Evidence quote not found verbatim in original transcript.")

            # 4. Timestamp validity
            timestamp_valid = True
            for ts in (cand.timestamp_start, cand.timestamp_end):
                if ts is not None:
                    if math.isnan(ts) or math.isinf(ts) or ts < 0.0:
                        timestamp_valid = False
                        reasons.append(f"Invalid negative or non-finite timestamp: {ts}.")
                    elif duration_seconds is not None and duration_seconds > 0 and ts > duration_seconds + 2.0:
                        timestamp_valid = False
                        reasons.append(
                            f"Timestamp {ts}s exceeds conversation duration ({duration_seconds}s)."
                        )
            if (
                cand.timestamp_start is not None
                and cand.timestamp_end is not None
                and cand.timestamp_end < cand.timestamp_start
            ):
                timestamp_valid = False
                reasons.append(
                    f"timestamp_end ({cand.timestamp_end}) precedes timestamp_start ({cand.timestamp_start})."
                )

            # 5. Contradiction detection
            contradiction_detected = False
            if evidence_matched and matched_segments and policy is not None:
                target_speakers = {
                    s.lower() for s in (policy.rule_config or {}).get("target_speakers", ["agent"])
                }
                matched_speakers = {s.speaker.lower() for s in matched_segments}
                if (
                    cand.speaker.lower() not in matched_speakers
                    and not (matched_speakers & target_speakers)
                ):
                    contradiction_detected = True
                    reasons.append(
                        f"Speaker attribution contradiction: claimed '{cand.speaker}', "
                        f"actual segment speaker(s)={sorted(matched_speakers)}."
                    )

            if cand.category == PolicyCategory.MISSING_DISCLOSURE.value and policy is not None:
                required_phrases = (policy.rule_config or {}).get("require_any_phrases", [])
                # Only target-speaker (agent) turns can satisfy a disclosure requirement. There is
                # deliberately NO fallback to the whole transcript: a customer or unattributed
                # speaker saying "this call is recorded" is not an agent disclosure.
                disclosure_speakers = {
                    sp.lower() for sp in (policy.rule_config or {}).get("target_speakers", ["agent"])
                }
                agent_text = " ".join(
                    s.text.lower() for s in segments if s.speaker.lower() in disclosure_speakers
                )
                if required_phrases and agent_text and any(
                    p.lower() in agent_text for p in required_phrases
                ):
                    contradiction_detected = True
                    reasons.append(
                        "Contradiction: mandatory disclosure phrase is actually present in agent turns."
                    )

            if cand.severity not in {s.value for s in Severity}:
                reasons.append(f"Invalid severity '{cand.severity}'.")

            passed = (
                confidence_valid
                and policy_ref_valid
                and evidence_matched
                and timestamp_valid
                and not contradiction_detected
                and not reasons
            )

            if passed:
                dedup_key = (cand.policy_code, norm_quote)
                if dedup_key in seen_verified_keys:
                    continue
                seen_verified_keys.add(dedup_key)
                verified.append(
                    VerifiedFindingRecord(
                        candidate=cand,
                        evidence_matched=True,
                        policy_ref_valid=True,
                        timestamp_valid=True,
                        confidence_valid=True,
                        contradiction_detected=False,
                        verification_status=VerificationStatus.VERIFIED.value,
                        rejection_reason=None,
                    )
                )
            else:
                rejected.append(
                    VerifiedFindingRecord(
                        candidate=cand,
                        evidence_matched=evidence_matched,
                        policy_ref_valid=policy_ref_valid,
                        timestamp_valid=timestamp_valid,
                        confidence_valid=confidence_valid,
                        contradiction_detected=contradiction_detected,
                        verification_status=VerificationStatus.REJECTED.value,
                        rejection_reason="; ".join(reasons),
                    )
                )

        unverifiable, unverifiable_reason = self._disclosure_unverifiable(segments, policies)

        return EngineExecutionReport(
            verified_findings=verified,
            rejected_findings=rejected,
            ai_succeeded=ai_succeeded,
            ai_error=ai_error,
            policy_engine_succeeded=policy_engine_succeeded,
            policy_engine_error=policy_engine_error,
            disclosure_unverifiable=unverifiable,
            disclosure_unverifiable_reason=unverifiable_reason,
        )

    @staticmethod
    def _disclosure_unverifiable(
        segments: list[SegmentRecord], policies: list[PolicySnapshot]
    ) -> tuple[bool, str | None]:
        """Detect mandatory-disclosure policies that cannot be evaluated for lack of agent speech."""
        blocked: list[str] = []
        for pol in policies:
            cfg = pol.rule_config or {}
            if not pol.enabled or not cfg.get("require_any_phrases"):
                continue
            targets = {sp.lower() for sp in cfg.get("target_speakers", ["agent"])}
            if not any(seg.speaker.lower() in targets for seg in segments):
                blocked.append(pol.code)
        if blocked:
            return True, (
                "No agent-attributed speech found; required disclosure(s) cannot be verified: "
                + ", ".join(sorted(blocked))
            )
        return False, None

    @staticmethod
    def evaluate_outcome(
        report: EngineExecutionReport,
        transcription_ok: bool,
        has_transcript_text: bool,
    ) -> OutcomeDecision:
        """Enforce the No-False-Compliance invariant across every execution stage.

        Precedence (first match wins):
          1. any failed stage                       -> FAILED / FAILED
          2. no transcript text                     -> INCOMPLETE / INDETERMINATE
          3. >=1 verified violation                 -> COMPLETED / FLAGGED
          4. >=1 unresolved rejected/unverified     -> COMPLETED / REVIEW_REQUIRED
          5. required disclosures unverifiable      -> INCOMPLETE / INDETERMINATE
          6. otherwise                              -> COMPLETED / COMPLIANT

        COMPLIANT is reachable ONLY when every candidate finding was either verified or never
        produced, every stage succeeded, and mandatory disclosures could actually be checked.
        Verified violations and unresolved findings are counted separately by the caller.
        """
        if not transcription_ok or not report.policy_engine_succeeded or not report.ai_succeeded:
            return OutcomeDecision(
                AuditStatus.FAILED.value, ComplianceOutcome.FAILED.value, ("STAGE_FAILURE",)
            )

        if not has_transcript_text:
            return OutcomeDecision(
                AuditStatus.INCOMPLETE.value,
                ComplianceOutcome.INDETERMINATE.value,
                ("NO_TRANSCRIPT_TEXT",),
            )

        # Defensive: a record sitting in `verified_findings` must carry a fully-passed
        # verification; anything else is treated as unresolved rather than trusted.
        genuinely_verified = [
            r
            for r in report.verified_findings
            if r.verification_status == VerificationStatus.VERIFIED.value
            and r.evidence_matched
            and r.policy_ref_valid
            and r.timestamp_valid
            and r.confidence_valid
            and not r.contradiction_detected
        ]
        unresolved_count = len(report.rejected_findings) + (
            len(report.verified_findings) - len(genuinely_verified)
        )

        reasons: list[str] = []
        if genuinely_verified:
            reasons.append("VERIFIED_VIOLATIONS")
        if unresolved_count:
            reasons.append("UNRESOLVED_REJECTED_FINDINGS")
        if report.disclosure_unverifiable:
            reasons.append("DISCLOSURE_UNVERIFIABLE")

        if genuinely_verified:
            return OutcomeDecision(
                AuditStatus.COMPLETED.value, ComplianceOutcome.FLAGGED.value, tuple(reasons)
            )
        if unresolved_count:
            return OutcomeDecision(
                AuditStatus.COMPLETED.value,
                ComplianceOutcome.REVIEW_REQUIRED.value,
                tuple(reasons),
            )
        if report.disclosure_unverifiable:
            return OutcomeDecision(
                AuditStatus.INCOMPLETE.value,
                ComplianceOutcome.INDETERMINATE.value,
                tuple(reasons),
            )
        return OutcomeDecision(
            AuditStatus.COMPLETED.value, ComplianceOutcome.COMPLIANT.value, ("NO_ISSUES_FOUND",)
        )

    @staticmethod
    def determine_final_outcome(
        report: EngineExecutionReport,
        transcription_ok: bool,
        has_transcript_text: bool,
    ) -> tuple[str, str]:
        """Backward-compatible (audit_status, compliance_outcome) view of evaluate_outcome()."""
        decision = IndependentVerificationEngine.evaluate_outcome(
            report, transcription_ok, has_transcript_text
        )
        return decision.audit_status, decision.compliance_outcome

"""Deterministic rule-based Policy Engine."""

import re
from typing import Iterable

from app.engines.contracts import CandidateFinding, PolicySnapshot, SegmentRecord


class DeterministicPolicyEngine:
    """Evaluates transcript segments against active versioned policy snapshots."""

    def evaluate(
        self,
        normalized_transcript: str,
        segments: list[SegmentRecord],
        policies: Iterable[PolicySnapshot],
    ) -> list[CandidateFinding]:
        """Run deterministic regex, keyword, and mandatory-disclosure checks."""
        if not normalized_transcript.strip():
            return []

        findings: list[CandidateFinding] = []
        active_policies = [p for p in policies if p.enabled]

        # Build fallback segment if caller supplied raw transcript only
        eval_segments = segments or [
            SegmentRecord(segment_index=0, speaker="agent", text=normalized_transcript, start_time=0.0, end_time=None)
        ]

        for policy in active_policies:
            config = policy.rule_config or {}
            target_speakers = {s.lower() for s in config.get("target_speakers", ["agent"])}

            # 1. Mandatory presence checks (e.g. missing required disclosures)
            required_phrases: list[str] = config.get("require_any_phrases", [])
            if required_phrases:
                agent_segments = [s for s in eval_segments if s.speaker.lower() in target_speakers]
                combined_agent_text = " ".join(s.text for s in agent_segments).lower()
                if agent_segments and not any(phrase.lower() in combined_agent_text for phrase in required_phrases):
                    anchor = agent_segments[0]
                    findings.append(
                        CandidateFinding(
                            policy_code=policy.code,
                            policy_version=policy.version,
                            policy_id=policy.policy_id,
                            policy_version_id=policy.policy_version_id,
                            category=policy.category,
                            severity=policy.severity,
                            confidence=0.98,
                            explanation=(
                                f"Mandatory disclosure check failed for policy {policy.code}: none of the "
                                f"required disclosure phrases appeared in agent turns."
                            ),
                            evidence_quote=anchor.text,
                            speaker=anchor.speaker,
                            timestamp_start=anchor.start_time,
                            timestamp_end=anchor.end_time,
                            source_engine="deterministic",
                            criticality_weight=policy.criticality_weight,
                        )
                    )

            # 2. Prohibited regex & keyword checks per segment
            patterns: list[str] = config.get("patterns", [])
            keywords: list[str] = config.get("keywords", [])

            for seg in eval_segments:
                if target_speakers and seg.speaker.lower() not in target_speakers:
                    continue

                matched_snippet: str | None = None
                match_reason: str = ""

                for pattern in patterns:
                    try:
                        m = re.search(pattern, seg.text, flags=re.IGNORECASE)
                    except re.error:
                        continue
                    if m:
                        matched_snippet = m.group(0)
                        match_reason = f"Matched prohibited pattern `{pattern}`"
                        break

                if matched_snippet is None:
                    seg_lower = seg.text.lower()
                    for kw in keywords:
                        idx = seg_lower.find(kw.lower())
                        if idx != -1:
                            matched_snippet = seg.text[idx : idx + len(kw)]
                            match_reason = f"Matched prohibited phrase `{kw}`"
                            break

                if matched_snippet is not None:
                    findings.append(
                        CandidateFinding(
                            policy_code=policy.code,
                            policy_version=policy.version,
                            policy_id=policy.policy_id,
                            policy_version_id=policy.policy_version_id,
                            category=policy.category,
                            severity=policy.severity,
                            confidence=0.95,
                            explanation=f"{policy.name}: {match_reason}.",
                            evidence_quote=seg.text if len(seg.text) <= 400 else matched_snippet,
                            speaker=seg.speaker,
                            timestamp_start=seg.start_time,
                            timestamp_end=seg.end_time,
                            source_engine="deterministic",
                            criticality_weight=policy.criticality_weight,
                        )
                    )

        return findings

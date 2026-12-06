"""Unit tests for Policy Engine, AI Evaluator, Verification Engine, Risk Engine, and STT."""

import io
import wave

from app.engines.contracts import CandidateFinding, PolicySnapshot, SegmentRecord
from app.engines.policy_engine import DeterministicPolicyEngine
from app.engines.risk_engine import RiskScoringEngine
from app.engines.verification_engine import IndependentVerificationEngine
from app.models.enums import PolicyCategory, Severity, VerificationStatus
from app.services.policy_service import PolicyService
from app.services.transcription import AudioIngestionAndSTTService, normalize_transcript_and_segments


def test_deterministic_policy_engine_detects_guarantees_and_missing_disclosure(db, seeded_tenants):
    tenant = seeded_tenants["alpha"]["tenant"]
    snapshots, bundle = PolicyService.get_active_snapshots(db, tenant.id)
    assert "FIN-GUAR-001:v1" in bundle

    res = normalize_transcript_and_segments(
        "Agent: Hello, I have a bond with guaranteed return of 15% and zero risk.\n"
        "Customer: Sounds nice."
    )
    findings = DeterministicPolicyEngine().evaluate(
        normalized_transcript=res.normalized_transcript,
        segments=res.segments,
        policies=snapshots,
    )
    codes = {f.policy_code for f in findings}
    assert "FIN-GUAR-001" in codes
    assert "MAND-DISC-007" in codes


def test_risk_scoring_engine_bounds_and_determinism(db, seeded_tenants):
    tenant = seeded_tenants["alpha"]["tenant"]
    snapshots, _ = PolicyService.get_active_snapshots(db, tenant.id)
    p = next(s for s in snapshots if s.code == "FIN-GUAR-001")

    engine = RiskScoringEngine()
    assert engine.score([]).risk_score == 0.0

    verifier = IndependentVerificationEngine()
    transcript = "Agent: This investment has a guaranteed return with zero risk."
    segs = [SegmentRecord(segment_index=0, speaker="agent", text="This investment has a guaranteed return with zero risk.", start_time=0.0, end_time=4.0)]
    cands = [
        CandidateFinding(
            policy_code=p.code,
            policy_version=p.version,
            category=p.category,
            severity=Severity.CRITICAL.value,
            confidence=0.95,
            explanation="Guarantee detected.",
            evidence_quote="guaranteed return with zero risk",
            speaker="agent",
            timestamp_start=0.0,
            timestamp_end=4.0,
            source_engine="deterministic",
        )
    ]
    report = verifier.verify(cands, transcript, segs, snapshots, duration_seconds=5.0)
    assert len(report.verified_findings) == 1
    assessment = engine.score(report.verified_findings)
    assert 0.0 < assessment.risk_score <= 100.0
    assert assessment.highest_severity == Severity.CRITICAL.value


def test_wav_validation_and_demo_stt(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    from app.core.config import get_settings

    get_settings.cache_clear()

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 8000)  # 1.0 second silent PCM WAV

    path, sha, dur = AudioIngestionAndSTTService.validate_and_store_audio(
        tenant_id="test-tenant",
        filename="sample_violation.wav",
        content=buf.getvalue(),
    )
    assert dur == 1.0
    assert len(sha) == 64

    # Demo mode performs NO speech recognition: a filename like "sample_violation.wav" must never
    # yield a transcript. Without a fallback transcript the call must fail loudly.
    import pytest

    from app.services.transcription import TranscriptionError

    with pytest.raises(TranscriptionError):
        AudioIngestionAndSTTService.transcribe_audio(path, known_duration=dur)

    stt = AudioIngestionAndSTTService.transcribe_audio(
        path, fallback_transcript="Agent: Hello there.", known_duration=dur
    )
    assert stt.simulated is True and stt.provider == "caller_supplied_transcript"
    get_settings.cache_clear()

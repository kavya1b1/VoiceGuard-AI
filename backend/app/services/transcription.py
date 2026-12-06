"""Audio staging/validation, speech-to-text provider handling, and transcript normalization.

Integrity rules (see docs/invariants.md):
  * The "demo" STT provider performs NO speech recognition. It never invents transcript text
    (the previous filename-dependent canned transcripts were removed). Genuine audio
    transcription requires either a functioning provider (openai_compatible) or a
    caller-supplied fallback transcript.
  * Every transcript carries provenance: `provider` and `simulated`. `simulated=True` means the
    text was NOT produced by recognizing the stored audio (caller-supplied / demo mode).
  * Real STT output has no speaker diarization, so segments are labelled "unknown" - never
    assumed to be the agent.
  * Uploads are size-limited WHILE STREAMING and content-sniffed; filenames never choose the
    storage path.
"""

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
from uuid import uuid4
import wave

import httpx

from app.core.config import get_settings
from app.core.exceptions import (
    ConfigurationError,
    PayloadTooLargeError,
    ProcessingError,
    ValidationError,
)
from app.engines.contracts import SegmentRecord
from app.schemas.conversation import TranscriptSegmentInput

ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}
UNKNOWN_SPEAKER = "unknown"

# Transcript provenance labels (stored on Conversation.transcription_provider)
PROVIDER_TEXT_INPUT = "text_input"
PROVIDER_CALLER_SUPPLIED = "caller_supplied_transcript"
PROVIDER_OPENAI_COMPATIBLE = "openai_compatible"

_SPEAKER_LINE_RE = re.compile(
    r"^(?:\[(?P<ts>\d{1,2}:\d{2}(?:\.\d+)?)\]\s*)?(?P<speaker>agent|customer|user|assistant|system|bot|caller|client|ai)\s*:\s*(?P<text>.+)$",
    flags=re.IGNORECASE,
)


class TranscriptionError(ProcessingError):
    """Raised when audio validation or speech-to-text transcription fails."""


@dataclass
class TranscriptionResult:
    raw_transcript: str
    normalized_transcript: str
    segments: list[SegmentRecord]
    duration_seconds: float | None
    language: str
    provider: str = PROVIDER_TEXT_INPUT
    simulated: bool = False
    model: str | None = None


@dataclass
class StagedAudio:
    """An audio upload that has been size-checked, content-sniffed and persisted to disk."""

    path: str
    sha256: str
    size_bytes: int
    extension: str
    detected_type: str
    duration_seconds: float | None


def compute_sha256(data: bytes) -> str:
    """Calculate SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


def parse_timestamp_str(ts_str: str) -> float:
    """Convert mm:ss(.ms) into seconds."""
    parts = ts_str.split(":")
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(ts_str)


def normalize_speaker_label(raw_speaker: str) -> str:
    low = raw_speaker.strip().lower()
    if low in {"agent", "assistant", "bot", "ai"}:
        return "agent"
    if low in {"customer", "user", "caller", "client"}:
        return "customer"
    return low or UNKNOWN_SPEAKER


def normalize_transcript_and_segments(
    raw_transcript: str | None,
    input_segments: list[TranscriptSegmentInput] | None = None,
    duration_seconds: float | None = None,
    provider: str = PROVIDER_TEXT_INPUT,
    simulated: bool = False,
    model: str | None = None,
    estimate_timestamps: bool = True,
) -> TranscriptionResult:
    """Normalize text transcripts and segments into canonical speaker-attributed turns.

    `estimate_timestamps=True` (text-only ingestion) synthesises approximate turn times from word
    counts. For text attached to REAL audio it must be False: invented times could contradict the
    recording, so unknown timestamps stay None unless the line carries an explicit [mm:ss] tag.
    """
    segments: list[SegmentRecord] = []

    if input_segments:
        for idx, seg in enumerate(input_segments):
            cleaned = re.sub(r"\s+", " ", seg.text).strip()
            if not cleaned:
                continue
            segments.append(
                SegmentRecord(
                    segment_index=len(segments),
                    speaker=normalize_speaker_label(seg.speaker),
                    text=cleaned,
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    confidence=seg.confidence,
                )
            )
        raw_text = raw_transcript or "\n".join(f"{s.speaker.title()}: {s.text}" for s in segments)
    else:
        raw_text = (raw_transcript or "").strip()
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        cursor_sec = 0.0
        for line in lines:
            m = _SPEAKER_LINE_RE.match(line)
            if m:
                speaker = normalize_speaker_label(m.group("speaker"))
                text = re.sub(r"\s+", " ", m.group("text")).strip()
                ts_raw = m.group("ts")
                start_t = parse_timestamp_str(ts_raw) if ts_raw else (cursor_sec if estimate_timestamps else None)
            else:
                # No recognised speaker label: do NOT assume the agent spoke it.
                speaker = UNKNOWN_SPEAKER
                text = re.sub(r"\s+", " ", line).strip()
                start_t = cursor_sec if estimate_timestamps else None
            if estimate_timestamps and start_t is not None:
                est_dur = max(2.0, round(len(text.split()) * 0.45, 2))
                end_t = round(start_t + est_dur, 2)
                cursor_sec = end_t
            else:
                end_t = None
            if text:
                segments.append(
                    SegmentRecord(
                        segment_index=len(segments),
                        speaker=speaker,
                        text=text,
                        start_time=start_t,
                        end_time=end_t,
                        confidence=1.0,
                    )
                )

    normalized_text = "\n".join(f"{s.speaker}: {s.text}" for s in segments)
    inferred_duration = duration_seconds
    if inferred_duration is None and segments:
        ends = [s.end_time for s in segments if s.end_time is not None]
        if ends:
            inferred_duration = max(ends)

    return TranscriptionResult(
        raw_transcript=raw_text,
        normalized_transcript=normalized_text,
        segments=segments,
        duration_seconds=inferred_duration,
        language="en",
        provider=provider,
        simulated=simulated,
        model=model,
    )


def sniff_audio_type(head: bytes) -> str | None:
    """Identify an audio container from its leading bytes (never trusts filename/Content-Type)."""
    if len(head) >= 12 and head[0:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[0:4] == b"OggS":
        return "ogg"
    if head[0:4] == b"fLaC":
        return "flac"
    if head[0:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "mp4"
    if head[0:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    return None


# extension -> sniffed container types that are acceptable for it
_EXT_TO_TYPES: dict[str, set[str]] = {
    ".wav": {"wav"},
    ".mp3": {"mp3"},
    ".m4a": {"mp4"},
    ".ogg": {"ogg"},
    ".flac": {"flac"},
    ".webm": {"webm"},
}


def stt_available() -> tuple[bool, str]:
    """Whether genuine speech-to-text can run, with a human-readable reason when it cannot."""
    settings = get_settings()
    if settings.whisper_provider != "openai_compatible":
        return False, (
            "No speech-to-text provider is configured (WHISPER_PROVIDER=demo performs no "
            "speech recognition). Supply a `fallback_transcript` with the audio, or configure "
            "an STT provider."
        )
    if not settings.whisper_api_key:
        return False, "WHISPER_API_KEY is missing for the openai_compatible STT provider."
    return True, ""


class AudioIngestionAndSTTService:
    """Stages uploaded audio safely and performs (or refuses to fake) speech-to-text."""

    @staticmethod
    def stage_stream(
        tenant_id: str,
        filename: str,
        read_chunk: Callable[[int], bytes],
    ) -> StagedAudio:
        """Persist an upload to disk chunk-by-chunk, enforcing the size limit WHILE streaming.

        At most one chunk is held in memory. As soon as the cumulative size exceeds the limit the
        partial file is deleted and PayloadTooLargeError is raised, without reading the rest.
        """
        settings = get_settings()
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            raise ValidationError(
                f"Unsupported audio format '{ext}'. Allowed: {sorted(ALLOWED_AUDIO_EXTENSIONS)}"
            )

        tenant_dir = Path(settings.upload_dir) / tenant_id
        tenant_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tenant_dir / f".incoming-{uuid4().hex}.part"
        limit = settings.max_audio_size_bytes
        chunk_size = max(4096, settings.upload_chunk_bytes)

        hasher = hashlib.sha256()
        total = 0
        head = b""
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = read_chunk(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise PayloadTooLargeError(
                            f"Audio file exceeds maximum size limit of {settings.max_audio_size_mb} MB."
                        )
                    if len(head) < 64:
                        head += chunk[: 64 - len(head)]
                    hasher.update(chunk)
                    out.write(chunk)

            if total == 0:
                raise ValidationError("Uploaded audio file is empty.")

            detected = sniff_audio_type(head)
            if detected is None or detected not in _EXT_TO_TYPES[ext]:
                raise ValidationError(
                    f"File content does not match the declared '{ext}' audio format "
                    f"(detected: {detected or 'unrecognised'})."
                )

            duration: float | None = None
            if detected == "wav":
                duration = AudioIngestionAndSTTService._validate_wav(tmp_path, total)

            sha256 = hasher.hexdigest()
            # Storage name is server-generated; the client filename never reaches the filesystem.
            dest = tenant_dir / f"{uuid4().hex}{ext}"
            os.replace(tmp_path, dest)
            return StagedAudio(
                path=str(dest),
                sha256=sha256,
                size_bytes=total,
                extension=ext,
                detected_type=detected,
                duration_seconds=duration,
            )
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _validate_wav(path: Path, file_size: int) -> float:
        settings = get_settings()
        try:
            with wave.open(str(path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                channels = wf.getnchannels()
                width = wf.getsampwidth()
        except (wave.Error, EOFError) as exc:
            raise ValidationError(f"Invalid or corrupted WAV file: {exc}") from exc
        if not (4000 <= rate <= 192_000):
            raise ValidationError(f"Unsupported WAV sample rate: {rate} Hz.")
        if not (1 <= channels <= 8) or width not in (1, 2, 3, 4):
            raise ValidationError("Unsupported WAV channel layout or sample width.")
        if frames <= 0:
            raise ValidationError("WAV file contains no audio frames.")
        if frames * channels * width > file_size:
            raise ValidationError("WAV header declares more audio data than the file contains (truncated).")
        duration = round(frames / float(rate), 2)
        if duration > settings.max_audio_duration_seconds:
            raise ValidationError(
                f"Audio duration {duration}s exceeds the {settings.max_audio_duration_seconds}s limit."
            )
        return duration

    @staticmethod
    def validate_and_store_audio(
        tenant_id: str,
        filename: str,
        content: bytes,
    ) -> tuple[str, str, float | None]:
        """Compatibility wrapper for in-memory bytes; delegates to the same streaming validator."""
        import io

        buf = io.BytesIO(content)
        staged = AudioIngestionAndSTTService.stage_stream(tenant_id, filename, buf.read)
        return staged.path, staged.sha256, staged.duration_seconds

    @staticmethod
    def transcribe_audio(
        audio_path: str,
        fallback_transcript: str | None = None,
        known_duration: float | None = None,
    ) -> TranscriptionResult:
        """Produce a transcript for stored audio - or fail. Never fabricates speech."""
        settings = get_settings()

        if fallback_transcript and fallback_transcript.strip():
            return normalize_transcript_and_segments(
                raw_transcript=fallback_transcript,
                duration_seconds=known_duration,
                provider=PROVIDER_CALLER_SUPPLIED,
                simulated=True,
                estimate_timestamps=False,
            )

        if not os.path.exists(audio_path):
            raise TranscriptionError("Audio recording file not found on storage.")

        ok, reason = stt_available()
        if not ok:
            raise TranscriptionError(reason)

        try:
            with open(audio_path, "rb") as fh:
                with httpx.Client(timeout=60) as client:
                    resp = client.post(
                        f"{settings.whisper_api_base_url.rstrip('/')}/audio/transcriptions",
                        headers={"Authorization": f"Bearer {settings.whisper_api_key}"},
                        files={"file": (Path(audio_path).name, fh, "application/octet-stream")},
                        data={"model": settings.whisper_model, "response_format": "verbose_json"},
                    )
                    resp.raise_for_status()
                    payload = resp.json()
        except Exception as exc:
            raise TranscriptionError(f"External Whisper transcription failed: {exc}") from exc

        text = (payload.get("text") or "").strip()
        parsed_segments: list[TranscriptSegmentInput] = []
        for seg in payload.get("segments") or []:
            txt = (seg.get("text") or "").strip()
            if txt:
                # Whisper performs no speaker diarization: never claim the agent said it.
                parsed_segments.append(
                    TranscriptSegmentInput(
                        speaker=UNKNOWN_SPEAKER,
                        text=txt,
                        start_time=seg.get("start"),
                        end_time=seg.get("end"),
                    )
                )
        if not text and not parsed_segments:
            raise TranscriptionError("STT provider returned an empty transcript.")
        return normalize_transcript_and_segments(
            raw_transcript=text,
            input_segments=parsed_segments or None,
            duration_seconds=payload.get("duration") or known_duration,
            provider=PROVIDER_OPENAI_COMPATIBLE,
            simulated=False,
            model=settings.whisper_model,
            estimate_timestamps=False,
        )

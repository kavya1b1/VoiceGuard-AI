"""Priority 2 + 6 regression tests: honest transcription provenance and safe streaming uploads."""

import io
import os
from pathlib import Path
import wave

from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.core.exceptions import PayloadTooLargeError, ValidationError
from app.services.transcription import (
    AudioIngestionAndSTTService,
    TranscriptionError,
    normalize_transcript_and_segments,
    sniff_audio_type,
)


def make_wav(seconds: float = 1.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


@pytest.fixture()
def upload_env(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("MAX_AUDIO_SIZE_MB", "1")
    monkeypatch.setenv("UPLOAD_CHUNK_BYTES", "4096")
    get_settings.cache_clear()
    yield tmp_path / "uploads"
    get_settings.cache_clear()


def _files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


# ---------------------------------------------------------------- Priority 2: transcription integrity
@pytest.mark.parametrize("name", ["guaranteed_return_violation.wav", "otp_request.wav", "clean_call.wav"])
def test_filename_never_determines_transcript(upload_env, name):
    path, _sha, dur = AudioIngestionAndSTTService.validate_and_store_audio("t1", name, make_wav())
    with pytest.raises(TranscriptionError) as exc:
        AudioIngestionAndSTTService.transcribe_audio(path, known_duration=dur)
    assert "no speech-to-text provider" in str(exc.value).lower()


def test_fallback_transcript_is_labelled_simulated(upload_env):
    path, _s, dur = AudioIngestionAndSTTService.validate_and_store_audio("t1", "a.wav", make_wav())
    res = AudioIngestionAndSTTService.transcribe_audio(
        path, fallback_transcript="Agent: Hello.\nCustomer: Hi.", known_duration=dur
    )
    assert (res.provider, res.simulated) == ("caller_supplied_transcript", True)
    # timestamps are NOT invented for text attached to real audio
    assert all(s.start_time is None and s.end_time is None for s in res.segments)


def test_text_ingestion_is_not_marked_simulated():
    res = normalize_transcript_and_segments("Agent: Hi")
    assert (res.provider, res.simulated) == ("text_input", False)


def test_unlabelled_text_is_not_assumed_to_be_agent():
    res = normalize_transcript_and_segments("Hello there\nAgent: Welcome")
    assert [s.speaker for s in res.segments] == ["unknown", "agent"]


def test_real_provider_without_key_is_refused(upload_env, monkeypatch):
    monkeypatch.setenv("WHISPER_PROVIDER", "openai_compatible")
    monkeypatch.setenv("WHISPER_API_KEY", "")
    get_settings.cache_clear()
    path, _s, _d = AudioIngestionAndSTTService.validate_and_store_audio("t1", "a.wav", make_wav())
    with pytest.raises(TranscriptionError):
        AudioIngestionAndSTTService.transcribe_audio(path)


def test_whisper_segments_are_unknown_speaker_and_not_simulated(upload_env, monkeypatch):
    monkeypatch.setenv("WHISPER_PROVIDER", "openai_compatible")
    monkeypatch.setenv("WHISPER_API_KEY", "k")
    get_settings.cache_clear()
    path, _s, _d = AudioIngestionAndSTTService.validate_and_store_audio("t1", "a.wav", make_wav())

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": "hello", "duration": 1.0, "segments": [{"text": "hello", "start": 0.0, "end": 0.9}]}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr("app.services.transcription.httpx.Client", _Client)
    res = AudioIngestionAndSTTService.transcribe_audio(path)
    assert res.provider == "openai_compatible" and res.simulated is False
    assert [s.speaker for s in res.segments] == ["unknown"]  # no diarization -> never "agent"


def test_api_exposes_provider_and_simulated_flag(client: TestClient, seeded_tenants, upload_env):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    r = client.post(
        "/api/v1/conversations/audio",
        headers=hdrs,
        files={"file": ("x.wav", make_wav(), "audio/wav")},
        data={"fallback_transcript": "Agent: This call is being recorded for compliance. Terms and conditions apply."},
    )
    assert r.status_code == 201, r.text
    conv = r.json()["conversation"]
    assert conv["transcription_provider"] == "caller_supplied_transcript"
    assert conv["transcription_simulated"] is True
    detail = client.get(f"/api/v1/conversations/{conv['id']}", headers=hdrs).json()
    assert detail["transcription_simulated"] is True
    # text ingestion
    t = client.post("/api/v1/conversations", headers=hdrs, json={"transcript": "Agent: hi", "process_sync": True})
    assert t.json()["conversation"]["transcription_simulated"] is False


def test_no_provider_no_transcript_is_rejected_before_any_file_is_stored(client, seeded_tenants, upload_env):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    r = client.post("/api/v1/conversations/audio", headers=hdrs, files={"file": ("x.wav", make_wav(), "audio/wav")})
    assert r.status_code == 422
    assert _files(upload_env) == []


def test_health_reports_simulated_stt(client, seeded_tenants):
    body = client.get("/api/v1/system/health").json()
    assert body["stt_simulated"] is True and body["evaluator_is_demo"] is True


# ---------------------------------------------------------------- Priority 6: streaming + validation
class _CountingReader:
    """Serves `total` bytes and records how many bytes were actually requested/consumed."""

    def __init__(self, head: bytes, total: int):
        self._head = head
        self.total = total
        self.consumed = 0
        self.max_chunk = 0

    def read(self, n: int) -> bytes:
        self.max_chunk = max(self.max_chunk, n)
        if self.consumed >= self.total:
            return b""
        out = bytearray()
        if self.consumed < len(self._head):
            out += self._head[self.consumed : self.consumed + n]
        out += b"\x00" * (min(n, self.total - self.consumed) - len(out))
        self.consumed += len(out)
        return bytes(out)


def test_size_limit_is_enforced_while_streaming_not_after_reading_everything(upload_env):
    limit = 1 * 1024 * 1024
    reader = _CountingReader(make_wav(0.01)[:44], total=500 * 1024 * 1024)  # 500 MB source
    with pytest.raises(PayloadTooLargeError):
        AudioIngestionAndSTTService.stage_stream("t1", "big.wav", reader.read)
    # aborted right after crossing the limit: nowhere near 500 MB was consumed
    assert reader.consumed <= limit + 4096
    assert reader.max_chunk == 4096  # bounded chunk size, never "read everything"
    assert _files(upload_env) == []  # partial file removed


def test_exact_limit_boundary(upload_env):
    ok = make_wav(0.01)
    AudioIngestionAndSTTService.stage_stream("t1", "ok.wav", io.BytesIO(ok).read)
    over = ok + b"\x00" * (1024 * 1024)
    with pytest.raises(PayloadTooLargeError):
        AudioIngestionAndSTTService.stage_stream("t1", "over.wav", io.BytesIO(over).read)


@pytest.mark.parametrize(
    "name,content",
    [
        ("evil.wav", b"MZ\x90\x00 this is an executable not audio" + b"\x00" * 100),
        ("script.mp3", b"<?php system($_GET['c']); ?>" + b"\x00" * 100),
        ("fake.wav", b"RIFF\x00\x00\x00\x00NOPE" + b"\x00" * 100),  # RIFF but not WAVE
        ("mismatch.mp3", make_wav()),  # valid WAV named .mp3
        ("empty.wav", b""),
        ("noext", make_wav()),
        ("a.exe", make_wav()),
    ],
)
def test_content_and_type_validation(upload_env, name, content):
    with pytest.raises(ValidationError):
        AudioIngestionAndSTTService.stage_stream("t1", name, io.BytesIO(content).read)
    assert _files(upload_env) == []


def test_truncated_and_corrupt_wav_rejected(upload_env):
    good = make_wav(1.0)
    with pytest.raises(ValidationError):
        AudioIngestionAndSTTService.stage_stream("t1", "t.wav", io.BytesIO(good[:200]).read)
    zero = io.BytesIO()
    with wave.open(zero, "wb") as wf:
        wf.setnchannels(1), wf.setsampwidth(2), wf.setframerate(8000)
    with pytest.raises(ValidationError):
        AudioIngestionAndSTTService.stage_stream("t1", "z.wav", io.BytesIO(zero.getvalue()).read)


def test_client_filename_never_reaches_filesystem(upload_env):
    staged = AudioIngestionAndSTTService.stage_stream("t1", "../../etc/passwd/../x.wav", io.BytesIO(make_wav()).read)
    p = Path(staged.path)
    assert p.parent == upload_env / "t1"
    assert ".." not in p.name and p.suffix == ".wav"
    assert oct(os.stat(p).st_mode & 0o777) == "0o600"
    assert not list((upload_env / "t1").glob(".incoming-*"))


def test_sniffing_known_containers():
    assert sniff_audio_type(b"RIFF\x00\x00\x00\x00WAVEfmt ") == "wav"
    assert sniff_audio_type(b"ID3\x04\x00") == "mp3"
    assert sniff_audio_type(b"\xff\xfb\x90\x00") == "mp3"
    assert sniff_audio_type(b"OggS") == "ogg" and sniff_audio_type(b"fLaC") == "flac"
    assert sniff_audio_type(b"\x00\x00\x00\x18ftypM4A ") == "mp4"
    assert sniff_audio_type(b"hello world!!") is None


# --- HTTP layer: body is capped as it ARRIVES (declared and chunked) ---------------------------
def test_http_declared_oversize_rejected_413_without_staging(client, seeded_tenants, upload_env):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    big = make_wav(0.01) + b"\x00" * (4 * 1024 * 1024)  # 4 MB > (1 MB limit + 2 MB framing headroom)
    r = client.post(
        "/api/v1/conversations/audio",
        headers=hdrs,
        files={"file": ("big.wav", big, "audio/wav")},
        data={"fallback_transcript": "Agent: hi"},
    )
    assert r.status_code == 413
    assert _files(upload_env) == []


def test_http_chunked_oversize_without_content_length_rejected(client, seeded_tenants, upload_env):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    boundary = "bnd123"
    hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    consumed = {"n": 0}

    def body():
        yield (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="big.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode()
        for _ in range(400):  # up to 400 MB of "data" offered
            consumed["n"] += 1024 * 1024
            yield b"\x00" * (1024 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    r = client.post("/api/v1/conversations/audio", headers=hdrs, content=body())
    assert r.status_code == 413
    assert _files(upload_env) == []


def test_http_non_audio_endpoints_have_small_body_cap(client, seeded_tenants, monkeypatch):
    monkeypatch.setenv("MAX_REQUEST_BODY_MB", "1")
    get_settings.cache_clear()
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    r = client.post("/api/v1/conversations", headers=hdrs, json={"transcript": "Agent: " + "a" * (2 * 1024 * 1024)})
    assert r.status_code == 413


def test_valid_upload_roundtrip_within_limit(client, seeded_tenants, upload_env):
    hdrs = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    r = client.post(
        "/api/v1/conversations/audio",
        headers=hdrs,
        files={"file": ("ok.wav", make_wav(1.0), "audio/wav")},
        data={"fallback_transcript": "Agent: hello"},
    )
    assert r.status_code == 201
    files = _files(upload_env)
    assert len(files) == 1 and files[0].suffix == ".wav"
    # idempotent replay does not store a second file
    r1 = client.post(
        "/api/v1/conversations/audio", headers=hdrs,
        files={"file": ("ok.wav", make_wav(1.0), "audio/wav")},
        data={"fallback_transcript": "Agent: hello", "idempotency_key": "k-1"},
    )
    n = len(_files(upload_env))
    r2 = client.post(
        "/api/v1/conversations/audio", headers=hdrs,
        files={"file": ("ok.wav", make_wav(1.0), "audio/wav")},
        data={"fallback_transcript": "Agent: hello", "idempotency_key": "k-1"},
    )
    assert r2.json()["idempotent_replay"] is True and len(_files(upload_env)) == n


# --- ASGI-level proof that reading stops at the cap (TestClient buffers client-side, so this is
# --- measured directly against the middleware) ------------------------------------------------
import asyncio  # noqa: E402

from app.core.body_limit import RequestBodyLimitMiddleware, RequestBodyTooLarge  # noqa: E402


def _run_middleware(limit: int, declared: int | None, chunks: int, chunk: int = 64 * 1024):
    state = {"received": 0, "reads": 0, "app_called": False, "sent": []}

    async def inner(scope, receive, send):
        state["app_called"] = True
        while True:
            msg = await receive()
            if not msg.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        state["reads"] += 1
        if state["reads"] > chunks:
            return {"type": "http.request", "body": b"", "more_body": False}
        state["received"] += chunk
        return {"type": "http.request", "body": b"\x00" * chunk, "more_body": True}

    async def send(message):
        state["sent"].append(message)

    headers = [(b"content-length", str(declared).encode())] if declared is not None else []
    scope = {"type": "http", "method": "POST", "path": "/x", "headers": headers}
    mw = RequestBodyLimitMiddleware(inner, default_limit=lambda: limit, path_limits=lambda: {})

    async def go():
        try:
            await mw(scope, receive, send)
        except RequestBodyTooLarge:
            state["raised"] = True

    asyncio.run(go())
    return state


def test_middleware_rejects_declared_oversize_without_reading_or_calling_app():
    st = _run_middleware(limit=1024 * 1024, declared=50 * 1024 * 1024, chunks=1000)
    assert st["sent"][0]["status"] == 413
    assert st["reads"] == 0 and st["app_called"] is False


def test_middleware_aborts_streamed_body_at_the_limit():
    limit = 1024 * 1024
    st = _run_middleware(limit=limit, declared=None, chunks=100_000)  # ~6.5 GB offered
    assert st.get("raised") or st["sent"][0]["status"] == 413
    assert st["received"] <= limit + 64 * 1024  # stopped within one chunk of the cap
    assert st["reads"] < 40


def test_middleware_allows_body_within_limit():
    st = _run_middleware(limit=1024 * 1024, declared=None, chunks=10)
    assert st["sent"][0]["status"] == 200

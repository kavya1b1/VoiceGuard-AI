"""Priority 9 regression tests: production defaults, credentials, JWT, tenant isolation, RBAC."""

from datetime import datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import jwt
import pytest

from app.core.config import LEGACY_DEFAULT_SECRET, Settings, get_settings, validate_production_secret
from app.core.security import create_access_token
from app.schemas.conversation import ConversationIngestRequest

REPO = Path(__file__).resolve().parents[3]
STRONG = "Zk3!pQ9vXw2LmN8aRt5Yb7Hc1Df6GjUe0Ox4Is"


def _prod(**overrides) -> dict:
    cfg = dict(
        app_env="production", secret_key=STRONG, database_url="postgresql://u:p@db/x",
        cors_origins="https://app.example.com", celery_task_always_eager=False,
        ai_provider="openai_compatible", whisper_provider="openai_compatible",
    )
    cfg.update(overrides)
    return cfg


# ------------------------------------------------------------------ production configuration
def test_valid_production_config_is_accepted():
    s = Settings(_env_file=None, **_prod())
    assert s.is_production and s.rate_limit_fails_open is False and s.sync_processing_allowed is False


@pytest.mark.parametrize(
    "override,fragment",
    [
        ({"secret_key": None}, "SECRET_KEY is not set"),
        ({"secret_key": LEGACY_DEFAULT_SECRET}, "publicly known"),
        ({"secret_key": "short-key-123"}, "at least 32"),
        ({"secret_key": "a" * 40}, "low entropy"),
        ({"secret_key": "please-change-me-" + "x9Q" * 10}, "placeholder"),
        ({"cors_origins": "*"}, "CORS_ORIGINS"),
        ({"database_url": "sqlite:///./x.db"}, "SQLite"),
        ({"celery_task_always_eager": True}, "EAGER"),
        ({"ai_provider": "demo"}, "AI_PROVIDER"),
        ({"whisper_provider": "demo"}, "WHISPER_PROVIDER"),
    ],
)
def test_unsafe_production_config_refuses_to_start(override, fragment):
    with pytest.raises(Exception) as exc:
        Settings(_env_file=None, **_prod(**override))
    assert fragment in str(exc.value)


def test_demo_providers_in_production_need_explicit_acknowledgement():
    ok = Settings(_env_file=None, **_prod(ai_provider="demo", whisper_provider="demo", allow_demo_providers_in_production=True))
    assert ok.stt_is_simulated is True


def test_no_hardcoded_default_secret_and_dev_key_is_ephemeral():
    a, b = Settings(_env_file=None, secret_key=None), Settings(_env_file=None, secret_key=None)
    assert a.secret_key and b.secret_key and a.secret_key != b.secret_key
    assert a.secret_key != LEGACY_DEFAULT_SECRET and len(a.secret_key) >= 32
    with pytest.raises(Exception):
        Settings(_env_file=None, secret_key="tooshort")
    assert LEGACY_DEFAULT_SECRET not in (REPO / "backend/app/core/config.py").read_text().split("LEGACY_DEFAULT_SECRET =")[0]
    for f in ("docker-compose.yml", ".env.example"):
        assert LEGACY_DEFAULT_SECRET not in (REPO / f).read_text(), f"{f} still ships the known secret"


def test_secret_validator_unit():
    assert validate_production_secret(STRONG) == []
    assert validate_production_secret(None)


def test_compose_has_no_default_secret_and_defaults_to_non_production():
    text = (REPO / "docker-compose.yml").read_text()
    assert "SECRET_KEY:?" in text and "APP_ENV:-production" not in text


def test_production_disables_interactive_docs():
    code = "from app.main import app; print(app.docs_url, app.openapi_url)"
    env = {**os.environ, **{"APP_ENV": "production", "SECRET_KEY": STRONG, "DATABASE_URL": "postgresql://u:p@db/x",
           "CORS_ORIGINS": "https://a.example.com", "AI_PROVIDER": "demo", "WHISPER_PROVIDER": "demo",
           "ALLOW_DEMO_PROVIDERS_IN_PRODUCTION": "true", "CELERY_TASK_ALWAYS_EAGER": "false"}}
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO / "backend", env=env, capture_output=True, text=True)
    assert out.stdout.strip().splitlines()[-1] == "None None", out.stderr[-500:]


# ------------------------------------------------------------------ demo vs production credentials
def _load_seed():
    spec = importlib.util.spec_from_file_location("vg_seed", REPO / "scripts" / "seed.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_demo_seed_refused_in_production(monkeypatch):
    seed = _load_seed()
    for k, v in {"APP_ENV": "production", "SECRET_KEY": STRONG, "DATABASE_URL": "postgresql://u:p@db/x",
                 "AI_PROVIDER": "demo", "WHISPER_PROVIDER": "demo", "ALLOW_DEMO_PROVIDERS_IN_PRODUCTION": "true",
                 "CELERY_TASK_ALWAYS_EAGER": "false"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ALLOW_DEMO_SEED_IN_PRODUCTION", raising=False)
    get_settings.cache_clear()
    with pytest.raises(SystemExit) as exc:
        seed.assert_demo_seeding_allowed()
    assert "bootstrap-admin" in str(exc.value)
    get_settings.cache_clear()


def test_demo_seed_allowed_outside_production():
    _load_seed().assert_demo_seeding_allowed()


@pytest.mark.parametrize("pw,ok", [("VoiceGuard@2026", False), ("AcmeGuard@2026", False), ("short1A!", False),
                                   ("alllowercaseletters", False), ("Tr0ub4dor&3-horse-staple", True)])
def test_bootstrap_password_policy(pw, ok):
    assert (_load_seed().validate_bootstrap_password(pw) == []) is ok


def test_public_config_hides_demo_credentials_in_production(client, monkeypatch):
    assert client.get("/api/v1/system/public-config").json()["show_demo_credentials"] is True
    for k, v in {"APP_ENV": "production", "SECRET_KEY": STRONG, "DATABASE_URL": "postgresql://u:p@db/x",
                 "AI_PROVIDER": "demo", "WHISPER_PROVIDER": "demo", "ALLOW_DEMO_PROVIDERS_IN_PRODUCTION": "true",
                 "CELERY_TASK_ALWAYS_EAGER": "false", "CORS_ORIGINS": "https://a.example.com"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    body = client.get("/api/v1/system/public-config").json()
    assert body["show_demo_credentials"] is False and body["environment"] == "production"


def test_login_requires_explicit_tenant(client):
    r = client.post("/api/v1/auth/login", json={"email": "admin@alpha.voiceguard.ai", "password": "AlphaPass123!"})
    assert r.status_code == 422  # no hard-coded default tenant


def test_login_works_and_failures_are_uniform(client, seeded_tenants):
    ok = client.post("/api/v1/auth/login", json={"email": "admin@alpha.voiceguard.ai", "password": "AlphaPass123!", "tenant_slug": "tenant-alpha"})
    assert ok.status_code == 200
    bad_user = client.post("/api/v1/auth/login", json={"email": "nobody@alpha.voiceguard.ai", "password": "whatever123", "tenant_slug": "tenant-alpha"})
    bad_pw = client.post("/api/v1/auth/login", json={"email": "admin@alpha.voiceguard.ai", "password": "wrongpass123", "tenant_slug": "tenant-alpha"})
    bad_tenant = client.post("/api/v1/auth/login", json={"email": "admin@alpha.voiceguard.ai", "password": "AlphaPass123!", "tenant_slug": "no-such"})
    assert {r.status_code for r in (bad_user, bad_pw, bad_tenant)} == {401}
    assert bad_user.json() == bad_pw.json() == bad_tenant.json()


# ------------------------------------------------------------------ JWT handling
def _forge(secret=None, alg="HS256", **claims):
    base = {"sub": "x", "tenant_id": "y", "iat": datetime.now(timezone.utc), "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    base.update(claims)
    base = {k: v for k, v in base.items() if v is not None}
    return jwt.encode(base, secret or get_settings().secret_key, algorithm=alg)


def test_jwt_rejections(client, seeded_tenants):
    admin = seeded_tenants["alpha"]["admin"]
    tid = str(seeded_tenants["alpha"]["tenant"].id)
    def status(tok):
        return client.get("/api/v1/conversations", headers={"Authorization": f"Bearer {tok}"}).status_code
    good = _forge(sub=str(admin.id), tenant_id=tid)
    assert status(good) == 200
    assert status(_forge(secret="wrong-secret-wrong-secret-wrong-secret!", sub=str(admin.id), tenant_id=tid)) == 401
    assert status(_forge(sub=str(admin.id), tenant_id=tid, exp=datetime.now(timezone.utc) - timedelta(minutes=1))) == 401
    assert status(_forge(sub=str(admin.id), tenant_id=None)) == 401
    assert status(_forge(sub=str(admin.id), tenant_id=tid, exp=None)) == 401  # tokens must expire
    assert status(jwt.encode({"sub": str(admin.id), "tenant_id": tid, "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, key="", algorithm="none")) == 401
    assert status("not-a-jwt") == 401
    assert client.get("/api/v1/conversations").status_code in (401, 403)


def test_token_cannot_change_role_or_tenant_of_the_user(client, seeded_tenants):
    viewer = seeded_tenants["alpha"]["viewer"]
    tid = str(seeded_tenants["alpha"]["tenant"].id)
    forged_role = _forge(sub=str(viewer.id), tenant_id=tid, role="admin")
    r = client.post("/api/v1/policies", headers={"Authorization": f"Bearer {forged_role}"},
                    json={"code": "X-1", "name": "x", "description": "d", "category": "abusive_language", "severity": "low",
                          "detection_method": "regex", "rule_config": {}})
    assert r.status_code == 403  # role comes from the database, not the token
    beta_tid = str(seeded_tenants["beta"]["tenant"].id)
    cross = _forge(sub=str(viewer.id), tenant_id=beta_tid)
    assert client.get("/api/v1/conversations", headers={"Authorization": f"Bearer {cross}"}).status_code == 401


# ------------------------------------------------------------------ tenant isolation + RBAC
def test_cross_tenant_access_is_denied_everywhere(client, seeded_tenants):
    a = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    b = {"Authorization": f"Bearer {seeded_tenants['beta']['admin_token']}"}
    r = client.post("/api/v1/conversations", headers=a, json={"transcript": "Agent: I guarantee returns.", "process_sync": True, "idempotency_key": "iso-1"})
    cid = r.json()["conversation"]["id"]
    for path in (f"/api/v1/conversations/{cid}", f"/api/v1/conversations/{cid}/findings", f"/api/v1/conversations/{cid}/audit-trail"):
        assert client.get(path, headers=b).status_code == 404, path
    assert client.post(f"/api/v1/conversations/{cid}/reprocess", headers=b).status_code == 404
    assert client.get("/api/v1/conversations", headers=b).json()["total"] == 0
    assert client.get("/api/v1/audit-logs", headers=b).json()["total"] == 0
    assert client.get("/api/v1/audit-logs", headers=a).json()["total"] > 0
    # idempotency keys are tenant-scoped: same key in another tenant creates a separate record
    r2 = client.post("/api/v1/conversations", headers=b, json={"transcript": "Agent: hello", "idempotency_key": "iso-1"})
    assert r2.json()["idempotent_replay"] is False and r2.json()["conversation"]["id"] != cid
    ov_b = client.get("/api/v1/analytics/overview", headers=b).json()
    assert ov_b["total_conversations"] == 1


def test_viewer_role_is_read_only(client, seeded_tenants):
    v = {"Authorization": f"Bearer {seeded_tenants['alpha']['viewer_token']}"}
    assert client.get("/api/v1/conversations", headers=v).status_code == 200
    assert client.post("/api/v1/conversations", headers=v, json={"transcript": "Agent: hi"}).status_code == 403
    assert client.post("/api/v1/conversations/audio", headers=v, files={"file": ("a.wav", b"RIFF", "audio/wav")}).status_code == 403
    assert client.post("/api/v1/policies", headers=v, json={}).status_code in (403, 422)


# ------------------------------------------------------------------ information disclosure
def test_health_does_not_leak_exception_text(client):
    from app.core.database import get_db
    from app.main import app

    class _Broken:
        def execute(self, *_a, **_k):
            raise RuntimeError("could not connect: postgresql://svc:S3CRET-PASSWORD@10.0.0.5/prod")

        def scalar(self, *_a, **_k):
            raise RuntimeError("S3CRET-PASSWORD")

        def close(self):
            pass

    app.dependency_overrides[get_db] = lambda: iter([_Broken()])
    body = client.get("/api/v1/system/health")
    assert "S3CRET" not in body.text and "10.0.0.5" not in body.text
    assert body.json()["status"] == "unavailable"


def test_metrics_endpoint_policy(client, monkeypatch):
    assert client.get("/metrics").status_code == 200  # development: open
    monkeypatch.setenv("METRICS_TOKEN", "tok-123")
    get_settings.cache_clear()
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer tok-123"}).status_code == 200
    monkeypatch.delenv("METRICS_TOKEN")
    for k, v in {"APP_ENV": "production", "SECRET_KEY": STRONG, "DATABASE_URL": "postgresql://u:p@db/x", "AI_PROVIDER": "demo",
                 "WHISPER_PROVIDER": "demo", "ALLOW_DEMO_PROVIDERS_IN_PRODUCTION": "true", "CELERY_TASK_ALWAYS_EAGER": "false",
                 "CORS_ORIGINS": "https://a.example.com"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    assert client.get("/metrics").status_code == 403  # production without a token: disabled


def test_nginx_does_not_publish_metrics_and_overwrites_forwarded_for():
    conf = (REPO / "frontend/nginx.conf").read_text()
    assert "location /metrics" not in conf
    assert "X-Forwarded-For $remote_addr" in conf and "proxy_add_x_forwarded_for" not in conf


def test_like_wildcards_in_search_are_literal(client, seeded_tenants):
    h = {"Authorization": f"Bearer {seeded_tenants['alpha']['admin_token']}"}
    for t in ("Agent: plain hello", "Agent: hello 100% sure"):
        client.post("/api/v1/conversations", headers=h, json={"transcript": t, "process_sync": True})
    assert client.get("/api/v1/conversations", headers=h, params={"search": "%"}).json()["total"] == 1
    assert client.get("/api/v1/conversations", headers=h, params={"search": "_"}).json()["total"] == 0


def test_sync_processing_is_ignored_in_production_style_config(session_factory, seeded_tenants, monkeypatch):
    from app.services.ingestion_service import IngestionService
    from app.workers import tasks

    monkeypatch.setenv("ALLOW_SYNC_PROCESSING", "false")
    monkeypatch.setenv("CELERY_TASK_ALWAYS_EAGER", "false")
    get_settings.cache_clear()
    sent = []
    monkeypatch.setattr(tasks.process_audit_job, "delay", lambda jid: type("R", (), {"id": "t1"})() if sent.append(jid) is None else None)
    s = session_factory()
    conv, job, _ = IngestionService.ingest_transcript(
        db=s, tenant_id=seeded_tenants["alpha"]["tenant"].id,
        req=ConversationIngestRequest(transcript="Agent: I guarantee returns", process_sync=True),
    )
    assert conv.audit_status == "pending" and sent == [str(job.id)]  # queued, NOT run inside the request
    s.close()

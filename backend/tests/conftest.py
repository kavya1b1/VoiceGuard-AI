"""Shared Pytest fixtures for unit, integration, invariant, and adversarial tests."""

from collections.abc import Generator
import os
from pathlib import Path
import tempfile

# Must be set BEFORE the app/settings are imported: a stable, non-production test secret.
os.environ.setdefault("SECRET_KEY", "pytest-only-secret-key-not-for-production-0123456789")
os.environ.setdefault("APP_ENV", "test")

import fakeredis
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.rate_limit import rate_limiter
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import Tenant, User
from app.models.enums import UserRole
from app.services.policy_service import PolicyService


@pytest.fixture(autouse=True)
def fake_redis_rate_limiter():
    """Back the Redis rate limiter with an isolated in-process fakeredis (real Lua semantics)."""
    server = fakeredis.FakeServer()
    client = fakeredis.FakeRedis(server=server)
    rate_limiter.use_client(client)
    yield client
    rate_limiter.use_client(None)


@pytest.fixture()
def test_db_engine(tmp_path: Path):
    """Create a fresh file-backed SQLite engine per test for WAL concurrency safety."""
    db_file = tmp_path / "test_voiceguard.db"
    url = f"sqlite:///{db_file}"
    eng = create_engine(url, connect_args={"check_same_thread": False}, pool_pre_ping=True)

    @event.listens_for(eng, "connect")
    def _pragma(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    Base.metadata.create_all(bind=eng)
    yield eng
    Base.metadata.drop_all(bind=eng)
    eng.dispose()


@pytest.fixture()
def session_factory(test_db_engine):
    return sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)


@pytest.fixture()
def db(session_factory) -> Generator[Session, None, None]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def seeded_tenants(db: Session) -> dict[str, dict]:
    """Create two isolated tenants with users and default policies."""
    t_a = Tenant(name="Tenant Alpha", slug="tenant-alpha")
    t_b = Tenant(name="Tenant Beta", slug="tenant-beta")
    db.add_all([t_a, t_b])
    db.flush()

    u_a_admin = User(
        tenant_id=t_a.id,
        email="admin@alpha.voiceguard.ai",
        full_name="Alpha Admin",
        hashed_password=hash_password("AlphaPass123!"),
        role=UserRole.ADMIN.value,
    )
    u_a_viewer = User(
        tenant_id=t_a.id,
        email="viewer@alpha.voiceguard.ai",
        full_name="Alpha Viewer",
        hashed_password=hash_password("AlphaPass123!"),
        role=UserRole.VIEWER.value,
    )
    u_b_admin = User(
        tenant_id=t_b.id,
        email="admin@beta.voiceguard.ai",
        full_name="Beta Admin",
        hashed_password=hash_password("BetaPass123!"),
        role=UserRole.ADMIN.value,
    )
    db.add_all([u_a_admin, u_a_viewer, u_b_admin])
    db.flush()

    PolicyService.seed_default_policies(db, t_a.id)
    PolicyService.seed_default_policies(db, t_b.id)
    db.commit()

    return {
        "alpha": {
            "tenant": t_a,
            "admin": u_a_admin,
            "viewer": u_a_viewer,
            "admin_token": create_access_token(u_a_admin.id, t_a.id, u_a_admin.role, u_a_admin.email),
            "viewer_token": create_access_token(u_a_viewer.id, t_a.id, u_a_viewer.role, u_a_viewer.email),
        },
        "beta": {
            "tenant": t_b,
            "admin": u_b_admin,
            "admin_token": create_access_token(u_b_admin.id, t_b.id, u_b_admin.role, u_b_admin.email),
        },
    }


@pytest.fixture()
def client(session_factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to isolated test DB and eager inline processing."""
    monkeypatch.setenv("CELERY_TASK_ALWAYS_EAGER", "true")
    monkeypatch.setenv("AI_PROVIDER", "demo")
    monkeypatch.setenv("WHISPER_PROVIDER", "demo")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    def _override_get_db():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    get_settings.cache_clear()

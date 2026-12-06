"""Priority 4 regression tests: audit events are append-only and survive conversation deletion.

Runs against SQLite always, and against REAL PostgreSQL when TEST_POSTGRES_URL is set (CI / the
remediation run did this). PostgreSQL-only tests prove triggers, privileges and the honest limit
(an owner/superuser can still drop the trigger => tamper-resistant, not tamper-proof).
"""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete, event, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.models import AuditEvent, Conversation, Tenant
from app.repositories import AuditJobRepository

PG_URL = os.environ.get("TEST_POSTGRES_URL")


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(not PG_URL, reason="TEST_POSTGRES_URL not set"))])
def engine(request, tmp_path):
    if request.param == "sqlite":
        eng = create_engine(f"sqlite:///{tmp_path/'imm.db'}", connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _fk(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(eng)
        yield eng
        eng.dispose()
    else:
        schema = f"t_{uuid4().hex[:10]}"
        admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(text(f"CREATE SCHEMA {schema}"))
        eng = create_engine(PG_URL, connect_args={"options": f"-csearch_path={schema}"})
        Base.metadata.create_all(eng)  # exercises the ORM DDL listeners (triggers) on PostgreSQL
        yield eng
        eng.dispose()
        with admin.connect() as c:
            c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


@pytest.fixture()
def seeded(engine):
    S = sessionmaker(bind=engine, expire_on_commit=False)
    with S() as s:
        tenant = Tenant(name="T", slug=f"t-{uuid4().hex[:6]}")
        s.add(tenant)
        s.flush()
        conv = Conversation(
            tenant_id=tenant.id, source="api", raw_transcript="Agent: hi", normalized_transcript="agent: hi",
            language="en", metadata_json={}, audit_status="pending", compliance_outcome="pending",
            risk_score=0.0, violation_count=0, verified_violation_count=0, unverified_finding_count=0,
        )
        s.add(conv)
        s.flush()
        for i in range(3):
            AuditJobRepository.append_event(
                s, tenant_id=tenant.id, conversation_id=conv.id, event_type=f"EV{i}", status="ok"
            )
        s.commit()
        return S, tenant.id, conv.id


def _count(S, conv_id):
    with S() as s:
        return s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.conversation_id == conv_id))


# ---------------------------------------------------------------- application-level protection
def test_orm_update_and_delete_are_rejected(seeded):
    S, _t, conv_id = seeded
    with S() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.conversation_id == conv_id)).first()
        ev.status = "tampered"
        with pytest.raises(ValueError):
            s.flush()
        s.rollback()
        ev = s.scalars(select(AuditEvent).where(AuditEvent.conversation_id == conv_id)).first()
        s.delete(ev)
        with pytest.raises(ValueError):
            s.flush()
        s.rollback()
    assert _count(S, conv_id) == 3


# ---------------------------------------------------------------- database-level protection
def test_bulk_statements_bypassing_the_orm_are_rejected_by_the_database(seeded):
    S, _t, conv_id = seeded
    with S() as s:
        with pytest.raises(DBAPIError):
            s.execute(update(AuditEvent).values(status="tampered"))
        s.rollback()
        with pytest.raises(DBAPIError):
            s.execute(delete(AuditEvent))
        s.rollback()
        with pytest.raises(DBAPIError):
            s.execute(text("UPDATE audit_events SET details = '{}'"))
        s.rollback()
        with pytest.raises(DBAPIError):
            s.execute(text("DELETE FROM audit_events WHERE 1=1"))
        s.rollback()
    assert _count(S, conv_id) == 3
    with S() as s:
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.status == "tampered")) == 0


# ---------------------------------------------------------------- cascade behaviour
def test_deleting_a_conversation_never_deletes_its_audit_history(seeded):
    S, _t, conv_id = seeded
    with S() as s:
        conv = s.get(Conversation, conv_id)
        s.delete(conv)  # ORM delete: no cascade into events
        s.commit()
    assert _count(S, conv_id) == 3
    with S() as s:
        assert s.get(Conversation, conv_id) is None


def test_raw_sql_conversation_delete_leaves_events(seeded):
    S, _t, conv_id = seeded
    with S() as s:
        s.execute(text("DELETE FROM conversations WHERE id = :i"), {"i": conv_id.hex if s.bind.dialect.name == "sqlite" else str(conv_id)})
        s.commit()
        assert s.scalar(select(func.count()).select_from(Conversation)) == 0
    assert _count(S, conv_id) == 3


def test_tenant_with_audit_history_cannot_be_deleted(seeded):
    S, tenant_id, conv_id = seeded
    with S() as s:
        with pytest.raises(DBAPIError):
            s.execute(text("DELETE FROM tenants WHERE id = :i"), {"i": tenant_id.hex if s.bind.dialect.name == "sqlite" else str(tenant_id)})
        s.rollback()
    assert _count(S, conv_id) == 3


def test_audit_events_have_no_fk_to_conversations_or_jobs(engine):
    from sqlalchemy import inspect

    fks = inspect(engine).get_foreign_keys("audit_events")
    referred = {fk["referred_table"] for fk in fks}
    assert referred == {"tenants"}
    assert all(fk["options"].get("ondelete") in ("RESTRICT", None) for fk in fks)


def test_append_still_works(seeded):
    S, tenant_id, conv_id = seeded
    with S() as s:
        AuditJobRepository.append_event(s, tenant_id=tenant_id, conversation_id=conv_id, event_type="LATE", status="ok")
        s.commit()
    assert _count(S, conv_id) == 4


# ---------------------------------------------------------------- PostgreSQL-only guarantees
pg_only = pytest.mark.skipif(not PG_URL, reason="TEST_POSTGRES_URL not set")


@pg_only
def test_postgres_truncate_is_blocked(engine, seeded):
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-only")
    S, _t, conv_id = seeded
    with S() as s:
        with pytest.raises(DBAPIError):
            s.execute(text("TRUNCATE audit_events"))
        s.rollback()
    assert _count(S, conv_id) == 3


@pg_only
def test_postgres_least_privilege_role_cannot_update_delete_truncate(engine, seeded):
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-only")
    """DB permissions layer: REVOKE UPDATE/DELETE/TRUNCATE for the runtime role (see db_hardening.sql)."""
    S, tenant_id, conv_id = seeded
    with engine.connect() as c:
        schema = c.execute(text("select current_schema()")).scalar()
    role = f"vg_app_{uuid4().hex[:8]}"
    admin = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as a:
            a.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD 'pw'"))
            a.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {role}"))
            a.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {role}"))
            a.execute(text(f"REVOKE UPDATE, DELETE, TRUNCATE ON {schema}.audit_events FROM {role}"))
        url = engine.url.set(username=role, password="pw")
        app_eng = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        with app_eng.connect() as c:
            c.execute(text("INSERT INTO audit_events (id, tenant_id, conversation_id, event_type, status, retry_count, details, created_at) "
                           "VALUES (gen_random_uuid(), :t, :c, 'X', 'ok', 0, '{}', now())"), {"t": tenant_id, "c": conv_id})
            c.commit()
            for stmt in ("UPDATE audit_events SET status='x'", "DELETE FROM audit_events", "TRUNCATE audit_events"):
                with pytest.raises(DBAPIError) as exc:
                    c.execute(text(stmt))
                assert "permission denied" in str(exc.value).lower()
                c.rollback()
        app_eng.dispose()
    finally:
        with admin.connect() as a:
            a.execute(text(f"REVOKE ALL ON SCHEMA {schema} FROM {role}"))
            a.execute(text(f"DROP OWNED BY {role}"))
            a.execute(text(f"DROP ROLE {role}"))
        admin.dispose()
    assert _count(S, conv_id) == 4


@pg_only
def test_postgres_owner_can_still_bypass_so_we_do_not_claim_tamper_proof(engine, seeded):
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-only")
    """Documents the honest limit: the table owner/superuser can drop the trigger.
    Hence docs say 'tamper-resistant', never 'tamper-proof'."""
    S, _t, conv_id = seeded
    with S() as s:
        s.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        s.execute(text("UPDATE audit_events SET status='owner-edit'"))
        s.rollback()  # we only prove it is possible; nothing is persisted
    assert _count(S, conv_id) == 3

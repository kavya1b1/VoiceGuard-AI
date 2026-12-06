-- VoiceGuard AI - least-privilege database roles (PostgreSQL).
-- Run ONCE as a superuser/owner, then point the application at voiceguard_app.
--
--   * voiceguard_owner : runs migrations, owns the tables. NEVER used by the running app.
--   * voiceguard_app   : runtime role. Can append and read audit_events, but can NOT
--                        UPDATE, DELETE or TRUNCATE them (in addition to the triggers).
--
-- Limits (be honest): a superuser or the table owner can still drop the triggers or re-grant
-- privileges. This makes the audit table tamper-RESISTANT against the application and
-- non-owner roles; it is not tamper-proof. For stronger guarantees add external, write-once
-- log shipping (e.g. WORM storage) or hash-chained events.

CREATE ROLE voiceguard_app LOGIN PASSWORD :'app_password';   -- psql -v app_password=...

GRANT CONNECT ON DATABASE voiceguard TO voiceguard_app;
GRANT USAGE ON SCHEMA public TO voiceguard_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO voiceguard_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO voiceguard_app;

-- the important part:
REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM voiceguard_app;
-- (or run `AUDIT_APP_ROLE=voiceguard_app alembic upgrade head`, which applies the same REVOKE)

-- keep future tables non-owner-writable by default if desired:
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO voiceguard_app;
-- (re-run the REVOKE above after adding tables if you use default privileges)

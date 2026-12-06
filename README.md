# VoiceGuard AI

**Autonomous voice-agent compliance auditing with independent evidence verification.**
Built for *Problem 4 – AI Voice Agent Safety & Invariant Verification* (VIT × Yubi Engineering Campus Challenge).

## What it does

VoiceGuard audits voice-agent conversations (text transcripts, or audio plus a transcript): a versioned
deterministic policy engine and a contextual evaluator propose findings, an **Independent Verification
Engine** checks each one against the transcript, and a deterministic 0–100 risk score is computed over
**verified** findings only. Every step is recorded in an append-only audit trail.

> **Read this before relying on it.** The offline *demo* mode uses a small hand-written heuristic
> evaluator (not a trained model; uncalibrated confidence) and performs **no speech recognition**. Both
> are clearly labelled in the UI/API, and measured limits are in `docs/benchmark_report.md`. For real use
> configure `AI_PROVIDER=openai_compatible` and `WHISPER_PROVIDER=openai_compatible`.

## Outcomes (`compliance_outcome`)

| Outcome | Meaning |
|---|---|
| `compliant` | every stage succeeded, nothing rejected/unresolved, required disclosures were verifiable |
| `flagged` | ≥ 1 **verified** violation |
| `review_required` | no verified violation, but ≥ 1 finding was rejected by verification (e.g. fabricated evidence) and is unresolved — **never** treated as compliant |
| `indeterminate` | no transcript text, or required agent disclosures cannot be verified (no agent-attributed speech) |
| `failed` / `pending` | a stage failed / not yet audited |

Verified violations and unresolved findings are counted separately (`verified_violation_count`,
`unverified_finding_count`); `outcome_reasons` explains the decision. Details: `docs/invariants.md`.

## Audio and transcription

* `WHISPER_PROVIDER=demo` (default) does **no** speech-to-text. Uploading audio then **requires** a
  `fallback_transcript`; the result is stored and displayed as **simulated** (`transcription_provider=
  caller_supplied_transcript`, `transcription_simulated=true`). Without it the upload is rejected (422)
  before anything is stored. File names never influence the transcript.
* `WHISPER_PROVIDER=openai_compatible` calls a real endpoint; Whisper has no speaker diarization, so
  segments are `unknown` speaker and such audio ends `indeterminate` unless speakers are labelled.
* Uploads: size limit enforced while streaming (body capped as it arrives, then chunked to disk), content
  sniffed against the extension, WAVs structurally validated, server-generated file names.

## Quick start (development / demo)

```bash
cp .env.example .env          # SECRET_KEY may stay empty in development (ephemeral key)
make seed                      # DEMO data: 105+ synthetic conversations, demo users
make run                       # API on :8000, Vite UI on :5173
make test                      # backend suite (SQLite + fakeredis; PG/Redis variants skip)
make benchmark                 # see docs/benchmark_report.md for how to read it
```

Docker Compose (PostgreSQL, Redis, worker+beat, API, nginx+React):

```bash
export SECRET_KEY=$(openssl rand -hex 32)    # required: there is no default
docker compose up --build                    # APP_ENV defaults to development (demo seed)
```

If the SQLite dev database predates this revision, run `make reset-dev-db && make seed` (the app logs
`sqlite_schema_out_of_date` otherwise).

### Demo credentials (development only)

Tenant `yubi-finserv`: `admin@voiceguard.ai`, `officer@voiceguard.ai`, `auditor@voiceguard.ai`, password
`VoiceGuard@2026`. These exist **only** after the demo seed, are **refused** when `APP_ENV=production`,
and the login page only shows/prefills them when `GET /api/v1/system/public-config` reports a
non-production environment.

## Production checklist

With `APP_ENV=production` the process **refuses to start** unless: `SECRET_KEY` is strong (≥ 32 chars, not
a placeholder), `DATABASE_URL` is PostgreSQL, `CORS_ORIGINS` has no `*`, `CELERY_TASK_ALWAYS_EAGER=false`,
and real AI/STT providers are configured (or `ALLOW_DEMO_PROVIDERS_IN_PRODUCTION=true` explicitly
acknowledges the demo limits). Then:

1. `AUDIT_APP_ROLE=<runtime_role> alembic upgrade head` (run migrations as a *different*, owner role) —
   revokes UPDATE/DELETE/TRUNCATE on `audit_events` from the runtime role; see `scripts/db_hardening.sql`.
2. Create the first admin: set `BOOTSTRAP_TENANT_SLUG/NAME`, `BOOTSTRAP_ADMIN_EMAIL/PASSWORD` and run
   `python scripts/seed.py --bootstrap-admin` (no demo data; password policy enforced).
3. Set `METRICS_TOKEN` (otherwise `/metrics` is disabled), `TRUSTED_PROXY_COUNT` (proxies in front of the
   API), and a reachable Redis — the rate limiter **fails closed** (503) in production if Redis is down.
4. Run `ANALYZE` after large bulk loads (autovacuum normally does it).

`/docs` and `/openapi.json` are disabled in production; `/system/health` returns sanitised details.

## Audit-log guarantees (and limits)

`audit_events` is append-only through ORM guards **and** database triggers (SQLite, PostgreSQL), history
survives conversation deletion (no cascading FK), and the runtime DB role can be denied UPDATE/DELETE.
It is **tamper-resistant, not tamper-proof**: the table owner/superuser can still drop the triggers, and
there is no hash chain or off-box copy.

## Testing

```bash
pytest                                                  # SQLite + fakeredis
TEST_POSTGRES_URL=postgresql+psycopg2://u:p@host/db \
TEST_REDIS_URL=redis://host:6379/0 pytest               # also runs real PostgreSQL/Redis variants
python scripts/evaluate_evaluator.py                    # evaluator FP/FN on hand-written sets
cd frontend && npm ci && npm run build                  # strict type-check + production build
```

There are no frontend unit tests. Exact results of the last run are in the remediation report and
`docs/benchmark_report.md`.

## Known limitations

Demo evaluator is weak on indirect/code-switched phrasing (0/16 on the untuned stress set); no
diarization; no human workflow to resolve `review_required`; no JWT revocation; no hash-chained audit log;
`process_sync` is ignored in production; no partitioning yet; end-to-end PostgreSQL/LLM/STT performance
not measured. See `docs/architecture.md` §5.

## Documentation

`docs/architecture.md` · `docs/invariants.md` · `docs/benchmark_report.md` · `SUBMISSION.md`

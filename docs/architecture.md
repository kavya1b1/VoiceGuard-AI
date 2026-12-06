# VoiceGuard AI — System Architecture

## 1. Style: modular monolith + async workers

FastAPI + SQLAlchemy 2 + Alembic on **PostgreSQL** (SQLite is for local/test runs only and is refused when
`APP_ENV=production`), **Redis** (Celery broker *and* distributed rate limiter) and **Celery** workers.
Stateless API nodes and audit workers scale independently.

## 2. Processing pipeline

```
Client ── POST /conversations | /conversations/audio (JWT, optional Idempotency-Key)
  │
  ▼  Edge: nginx (no public /metrics, overwrites X-Forwarded-For, security headers)
  ▼  RequestBodyLimitMiddleware  – 413 on declared OR streamed bytes over the cap (audio path: audio limit + 2 MB
  │                                framing; every other path: MAX_REQUEST_BODY_MB)
  ▼  Redis sliding-window limiter (Lua, atomic, Redis clock) – 429 / 503 (fail-closed in production)
  ▼  Ingestion
  │   • idempotency replay check FIRST (no I/O on replays)
  │   • audio: STT availability check (provider or fallback transcript) BEFORE touching storage
  │   • stream upload → disk in bounded chunks, hard limit, magic-byte sniff, WAV validation, 0600, server-chosen name
  │   • persist Conversation (+ transcription_provider / transcription_simulated) + segments + AuditJob + event
  │   • dispatch → Celery; records dispatch_count / last_dispatched_at / next_dispatch_at
  ▼  Celery worker (acks_late) – atomic optimistic claim (lock_version)
  │   STT (only if no transcript; demo STT never fabricates) → policy engine → AI evaluator
  │   → Independent Verification Engine → evaluate_outcome() → risk score (VERIFIED findings only)
  │   → atomic Conversation update + findings + verification results + append-only events
  ▼  Analytics (SQL aggregation only, tenant + date window) · React UI · Prometheus (/metrics, token-gated)
```

## 3. Key design decisions in this revision

* **Outcome logic** is one pure function, `evaluate_outcome()` (precedence table in `invariants.md`);
  `determine_final_outcome()` is a thin wrapper. New state `review_required`; `indeterminate` also covers
  unverifiable disclosures. A job whose audit ended `indeterminate`/`review_required` is a *completed job*
  (so it is not eligible for failure retries).
* **Speaker attribution is never assumed.** Unlabelled lines and STT segments are `unknown`; agent policies
  only inspect `agent` segments; prompt-injection checks apply to every speaker. Consequence: real STT
  audio without diarization or a labelled transcript ends `indeterminate`, not `compliant` — safe, but a
  diarization step is needed for useful automatic audits of raw audio.
* **Timestamps are not invented for text attached to real audio** (they stay null unless tagged). The
  verifier had correctly rejected fabricated times that exceeded the recording's duration.
* **Analytics** (`analytics_service.py`, `api/v1/system.py`): COUNT/SUM/AVG/GROUP BY in the database,
  findings filtered with a semi-join on the conversation cohort (a `JOIN` form measured 28.6 s at 20k rows
  on SQLite), nearest-rank percentiles, ≤ 366-day window (default 30), paginated policy performance.
  New composite indexes: conversations `(tenant, created_at, audit_status)`, findings
  `(tenant, verification_status, severity)` and `(tenant, policy_code, verification_status)`, metrics
  `(tenant, recorded_at, total_duration_ms)`, jobs `(status, next_dispatch_at, created_at)`, events
  `(tenant, event_type, created_at)`.
* **Audit events** have no FK to conversations/jobs, are protected by ORM guards + DB triggers + optional
  revoked privileges, and the tenant FK is `RESTRICT`. See `invariants.md` for the honest limits.
* **Recovery**: per-job exponential backoff (`QUEUED_REDISPATCH_AFTER_SECONDS`, doubling, cap 1 h), batch
  limit, optimistic-lock claim, visible dead-letter after `QUEUED_REDISPATCH_MAX_ATTEMPTS`.
* **Rate limiting**: sliding window in a single Lua script keyed by client IP (`X-Forwarded-For` honoured
  only for `TRUSTED_PROXY_COUNT` proxies); stricter per-account and per-IP limits on `/auth/login`.
  Failure policy: fail **open** in development, fail **closed** (503) in production unless overridden.
* **Configuration safety**: no hard-coded secret; in production the process refuses to start without a
  strong `SECRET_KEY` (≥ 32 chars, not a placeholder, ≥ 10 distinct characters), with wildcard CORS, SQLite,
  eager Celery, or demo providers (unless `ALLOW_DEMO_PROVIDERS_IN_PRODUCTION=true`). Interactive docs are
  disabled and `/metrics` requires `METRICS_TOKEN` in production; `/system/health` is sanitised.
* **Credentials**: demo accounts (`VoiceGuard@2026`, …) are created only by the demo seed and are refused in
  production. Production uses `python scripts/seed.py --bootstrap-admin` (password policy enforced). The
  login screen shows/prefills demo credentials only when `GET /system/public-config` says so.

## 4. Capacity model (arithmetic, not a measurement)

100,000 calls/day ≈ 1.16 calls/s average, ≈ 9.3 calls/s at an assumed 8× peak. With an external LLM at
~1.2 s/call that needs ≈ 12 busy worker slots (provision ~24). Measured demo-mode end-to-end latency on the
test machine was ~150–180 ms average including HTTP, SQLite and the heuristic evaluator
(`benchmark_report.md`); it says nothing about PostgreSQL or networked LLM latency. Raw storage is
estimated at up to ~50 GB/month before partitioning; monthly range partitioning of `conversations`,
`audit_findings`, `audit_events` is the planned next step (**not implemented**; note the audit-event
trigger and partitioning must be combined deliberately).

## 5. Known limitations

* The demo evaluator is a small hand-written heuristic: 0/16 on a hard, untuned paraphrase set
  (`benchmark_report.md` §5). Use a real model in production.
* No diarization, no human review workflow for `review_required`, no JWT revocation/refresh, no account
  lockout beyond rate limiting, no hash-chained or off-box audit log.
* `process_sync` is ignored in production-style configs (queued instead).
* No frontend automated tests (only strict type-check + production build).

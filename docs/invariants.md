# VoiceGuard AI — System Invariants & Verification

Invariants 1–10 existed originally; this revision **corrects the enforcement of 2, 4 and 10** (the original
wording over-claimed) and adds 11–14. Each row names the real tests. Tests marked **(PG)** / **(Redis)**
also run against real PostgreSQL / Redis when `TEST_POSTGRES_URL` / `TEST_REDIS_URL` are set; otherwise the
SQLite / fakeredis variants run.

| # | Invariant | Enforcement | Tests |
|---|---|---|---|
| 1 | **Evidence Integrity** — every finding's `evidence_quote` appears verbatim in the transcript | `IndependentVerificationEngine` whitespace-normalised substring match; unmatched ⇒ `rejected` | `test_invariant_1_evidence_integrity` |
| 2 | **No False Compliance** — `compliant` is reachable only when nothing is failed, unresolved or unverifiable | `evaluate_outcome()` precedence below. *Correction:* previously a rejected (e.g. fabricated) finding was ignored and the call could be `compliant` | `tests/invariants/test_no_false_compliance.py` (`test_compliant_is_unreachable_for_every_unsafe_combination` is exhaustive), `test_invariant_2_…` |
| 3 | **Idempotency** | `UNIQUE(tenant_id, idempotency_key)` + replay handler; audio replays return before any file is stored | `test_invariant_3_idempotency`, `test_valid_upload_roundtrip_within_limit` |
| 4 | **Audit Immutability** (tamper-*resistant*) | 3 layers, see below. *Correction:* previously only an ORM `before_update` hook, and the FK `ON DELETE CASCADE` deleted history with the conversation | `tests/regression/test_audit_immutability.py` **(PG)** |
| 5 | **Confidence Validity** | DB `CHECK (0 ≤ confidence ≤ 1)` + verifier bounds | `test_invariant_5_confidence_validity` |
| 6 | **Policy Versioning** | immutable `PolicyVersion` snapshots recorded on jobs/findings/events | `test_invariant_6_policy_versioning` |
| 7 | **Safe Failure** | AI errors ⇒ `AI_EVALUATION_FAILED`, `failed`, `last_error`; never compliant | `test_invariant_7_safe_failure` |
| 8 | **Concurrency Safety** | atomic `UPDATE … WHERE lock_version = :v`; stray messages cannot re-claim an exhausted `failed` job | `test_invariant_8_…`, `test_exhausted_failed_job_is_not_reclaimed_by_stray_message` |
| 9 | **Tenant Isolation** | every query filtered by token-derived `tenant_id`; role/tenant come from the DB user, never from token claims; 404 across tenants | `test_invariant_9_…`, `test_cross_tenant_access_is_denied_everywhere`, `test_token_cannot_change_role_or_tenant_of_the_user` |
| 10 | **Processing Recovery without queue flooding** | `acks_late`; sweep re-sends only jobs whose per-job exponential backoff elapsed, in bounded batches, claimed by optimistic lock; exhaustion ⇒ visible dead-letter. *Correction:* previously every QUEUED job older than 30 s was re-sent every sweep | `tests/regression/test_distributed_reliability.py` **(Redis)** |
| 11 | **Transcription Integrity** | demo STT performs **no** recognition and never invents text; audio needs a real STT provider or a caller-supplied transcript, which is stored as `simulated`; filenames never influence content; STT output is `unknown` speaker | `tests/regression/test_transcription_and_uploads.py` |
| 12 | **Bounded Upload Resources** | body capped as it arrives (ASGI middleware: declared and chunked), file streamed to disk in bounded chunks with a hard limit, content sniffed, WAV structurally validated, server-generated storage names, mode 0600 | same file |
| 13 | **Disclosure Verifiability** | if an enabled policy requires an agent disclosure but no agent-attributed speech exists, outcome is `indeterminate`; customer/unknown speech never satisfies it | `test_no_identifiable_agent_speech_is_indeterminate_not_compliant`, `test_customer_saying_recorded_…` |
| 14 | **Evaluator Honesty** | demo evaluator confidence capped at 0.80, findings and version label state "demo heuristic"; FP/FN measured on held-out sets | `tests/regression/test_evaluator_generalization.py`, `docs/benchmark_report.md` §5 |

## Outcome precedence (`IndependentVerificationEngine.evaluate_outcome`)

| Order | Condition | `audit_status` / `compliance_outcome` |
|---|---|---|
| 1 | any stage failed (transcription, policy engine, AI) | `failed` / `failed` |
| 2 | no transcript text | `incomplete` / `indeterminate` |
| 3 | ≥ 1 **verified** violation | `completed` / `flagged` (unresolved count still recorded separately) |
| 4 | ≥ 1 rejected / unverified finding, none verified | `completed` / **`review_required`** |
| 5 | required disclosure unverifiable (no agent speech) | `incomplete` / `indeterminate` |
| 6 | otherwise | `completed` / `compliant` |

`verified_violation_count` and `unverified_finding_count` are kept distinct, `outcome_reasons` carries
machine-readable codes (`UNRESOLVED_REJECTED_FINDINGS`, `DISCLOSURE_UNVERIFIABLE`, …) and the
`AUDIT_FINALIZED` event repeats them. `review_required` is a *state*, not a sticky flag: a clean
re-run can become `compliant`. There is **no human-resolution workflow yet** (a limitation): reviewers
cannot currently mark a rejected finding resolved. The compliance rate = compliant ÷ all *completed*
audits, so `review_required` counts against it.

## Audit immutability — exactly what is and is not guaranteed

1. **ORM**: `before_update` / `before_delete` listeners raise.
2. **Database triggers** (SQLite and PostgreSQL): `BEFORE UPDATE/DELETE` row triggers, plus
   `BEFORE TRUNCATE` on PostgreSQL. These stop bulk ORM statements and raw SQL from any client.
3. **Privileges** (PostgreSQL): `REVOKE UPDATE, DELETE, TRUNCATE ON audit_events` from the runtime role
   (`AUDIT_APP_ROLE=… alembic upgrade head`, or `scripts/db_hardening.sql`); verified with a real
   non-owner role ("permission denied").
4. **Cascade review**: `audit_events.conversation_id` / `audit_job_id` are plain indexed UUIDs, not
   foreign keys — a FK `CASCADE` would delete history and `SET NULL` would be an UPDATE the triggers must
   reject. `tenant_id` is `ON DELETE RESTRICT`. Deleting a conversation leaves its events
   (`test_deleting_a_conversation_never_deletes_its_audit_history`).

**Not claimed:** the table is **not tamper-proof**. The table owner or a superuser can disable the
triggers (`test_postgres_owner_can_still_bypass_…` demonstrates this on purpose). There is no hash
chain or external write-once log. Use separate owner/runtime roles and ship events to WORM storage if you
need stronger guarantees. SQLite offers triggers only (no privilege separation).

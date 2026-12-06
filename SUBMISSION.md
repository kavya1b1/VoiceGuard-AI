**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Kavya Gupta

**Institution & Roll Identifier:** VIT Bhopal | 23BAI10538

**GitHub Repository Link:** https://github.com/kavya1b1/VoiceGuard-AI

**Target Commit Hash:** b78d05ab55a3702ffce96b61ebd66ab70ec15531

---

## 1. Problem Definition
Voice agents handling 100,000 daily financial calls risk hallucinated guarantees, missing disclosures, unauthorized promises, credential harvesting and prompt injection. LLM auditors can fabricate quotations or silently pass calls they failed to analyse. VoiceGuard AI enforces deterministic invariants, independent evidence verification and a tamper-resistant audit trail.

## 2. Solution Approach
Calls arrive as JSON transcripts or audio. A versioned policy engine and a contextual evaluator propose findings; an **Independent Verification Engine** checks each against the transcript; risk (0–100) counts verified findings only. Offline demo mode uses a hand-written lexical/negation heuristic (not a trained model, uncalibrated confidence) and performs **no speech recognition**: audio needs a real STT provider or a caller-supplied transcript, stored and displayed as *simulated*. OpenAI-compatible LLM/Whisper endpoints are supported.

## 3. User Interface
React + TypeScript + Tailwind + Recharts: Dashboard, Conversation Audits (ingestion modal), Conversation Detail (transcript, evidence checks, audit timeline, transcription provider/simulated badge, review-required explanation), Policies, Analytics (windowed), Audit Logs, System Health. Demo credentials appear only outside production.

## 4. Architecture
Modular monolith: FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis, Celery. Uploads are capped as they stream; analytics are SQL aggregations with date windows, pagination and composite indexes; a Lua-scripted Redis limiter is shared across API nodes. Production start-up refuses weak secrets, wildcard CORS, SQLite or unacknowledged demo providers.

## 5. Invariants
Tests live in `backend/tests/`; see `docs/invariants.md`.
1. **Evidence integrity:** quotes must appear verbatim.
2. **No false compliance:** `compliant` requires no failed stage, no rejected or unresolved finding, and verifiable disclosures. Rejected findings yield `review_required`; no agent speech yields `indeterminate`. (Earlier, rejected findings were ignored; fixed.)
3. **Idempotency**, 5. **confidence bounds**, 6. **policy versioning**, 7. **safe failure**, 9. **tenant isolation** (role/tenant never taken from token claims).
4. **Audit immutability:** ORM guards, DB triggers (SQLite/PostgreSQL), revocable privileges, no cascading FK so history survives conversation deletion. Tamper-*resistant*, not tamper-proof: an owner or superuser can drop triggers.
8. **Concurrency:** optimistic locking.
10. **Recovery:** per-job exponential backoff, bounded batches, visible dead-lettering (earlier, backlogs were re-sent every sweep).

## 6. Measured Results (this machine: 1 vCPU Linux; details in `docs/benchmark_report.md`)
- **Tests:** 197 passed, 3 skipped against real PostgreSQL 16 and Redis 7; 175 passed, 25 skipped without them (originally 19 tests). Frontend build passes; no frontend tests exist.
- **Throughput (3 runs, SQLite):** original 44.1–46.7 req/s, remediated 44.4–51.8; no measurable regression.
- **Analytics, 20k conversations:** old in-memory version 3.5 s and 90 MB heap; new 0.2 s and 0.4 MB. The benchmark exposed a 33 s JOIN-planning defect, fixed and regression-tested.
- **Evaluator** (hand-written sets, not real data): clean first-run holdout recall 95.7% (0/33 false positives); original TF-IDF 0%. On an untuned hard set recall is **0/16** with one false positive. It handles simple paraphrases only.

## 7. Trade-offs & Limits
Heuristic demo evaluator versus a real model; SQLite for tests versus PostgreSQL for production. No diarization (STT speech is `unknown`, so raw audio ends `indeterminate`), no human review workflow, no JWT revocation, no hash-chained log, partitioning unimplemented, PostgreSQL/LLM end-to-end performance unmeasured.

## 8. AI Assistance Audit Log
AI assistance scaffolded code and tests; everything was executed. Flaws caught: stale `policy.versions` breaking a foreign key; an agent-creation race; fabricated timestamps rejected by the verifier; `%` unescaped in PostgreSQL trigger DDL (visible only on real PostgreSQL); the 33 s analytics join; migration `0001` missing eleven declared indexes.

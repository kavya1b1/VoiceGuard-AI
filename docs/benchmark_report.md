# VoiceGuard AI — Benchmark, Scalability & Evaluator Report

All numbers below were **measured in this remediation run** (2026-12-05/06) and can be reproduced with
the commands in §6. Nothing here is projected from another machine. The figures in earlier revisions of
this file (e.g. "178.81 req/s") came from a different machine and are **superseded**.

## 1. Environment (what was actually measured)

| Item | Value |
|---|---|
| Machine | Linux 6.18 x86_64, **1 vCPU** shared sandbox, Python 3.12.3 |
| API/DB for `scripts/benchmark.py` | FastAPI in-process `TestClient`, **SQLite WAL** (not PostgreSQL) |
| Rate limiter | **Real Redis 7.0.15** on localhost (`BENCH_REDIS_URL`) |
| AI evaluator | offline **demo heuristic** (no network LLM, no real STT) |
| PostgreSQL checks | Real PostgreSQL 16.15 on localhost (tests + analytics profiling) |

Single node, tiny machine, no network hops to the database, LLM or STT: treat all absolute values as
*relative* indicators only.

## 2. Ingest + synchronous audit throughput (200 requests, 8 threads, 3 runs each)

Original code and remediated code were run **on the same machine back-to-back**:

| Run | Original req/s | Original avg / p95 / p99 ms | Remediated req/s | Remediated avg / p95 / p99 ms |
|---|---|---|---|---|
| 1 | 46.71 | 165.4 / 710.5 / 1260.0 | 44.40 | 176.0 / 780.9 / 1366.2 |
| 2 | 44.05 | 177.1 / 800.4 / 1561.0 | 51.75 | 150.9 / 564.2 / 1689.2 |
| 3 | 44.07 | 175.1 / 727.3 / 1796.4 | 47.24 | 163.7 / 861.0 / 1358.8 |

Error count: 0 / 200 in all six runs. **Range: original 44.1–46.7 req/s; remediated 44.4–51.8 req/s —
no measurable regression** (run-to-run noise on a shared 1-vCPU box is larger than the difference), even
with the added Redis limiter round-trip, stricter validation and the new evaluator.

## 3. Analytics at scale (Priority 3)

20,000 conversations, 10,000 findings, 20,000 processing metrics, one tenant, SQLite.

| Measurement | Result |
|---|---|
| **Defect found by this benchmark:** first DB-side version used `JOIN conversations` for findings | `/analytics/overview` **33,483 ms** (SQLite planner probed the tenant-wide findings index once per conversation) |
| Fixed (semi-join `conversation_id IN (cohort)`) | `/analytics/overview` **185 ms**, `/analytics/violations` **215 ms** |
| Old implementation (loads all rows into memory) vs new, same data, `tracemalloc` | old `get_overview` 3,455 ms / **90.2 MB** peak heap; new 232 ms / **0.4 MB** |
| | old `get_violations` 2,409 ms / 88.2 MB; new 195 ms / 0.4 MB |

Caveats: `tracemalloc` slows both sides; the seeded rows have **empty transcripts**, so the old
implementation's memory is *understated* (real transcripts are KBs each).

**PostgreSQL 16, same data:** `overview` ≈ 68 ms and `violations` ≈ 54 ms **with fresh planner
statistics**; ≈ 1.4–1.6 s **before** autovacuum/`ANALYZE` has run on a just-bulk-loaded table
(default estimates choose a worse plan). Run `ANALYZE` after bulk imports; production autovacuum
normally does this. `test_overview_stays_fast_at_20000_conversations` guards the <2 s bound on both
engines (it runs `ANALYZE` first).

Percentiles use the nearest-rank method (COUNT + one `OFFSET` lookup each), identical on both engines.
Windows default to 30 days and are capped at 366 days; per-policy results are paginated.

## 4. Redis limiter and recovery (Priority 5) — measured behaviour

* 400 requests from 32 threads against **real Redis**, limit 50 → exactly **50 admitted**
  (`test_atomic_under_concurrency_exactly_limit_admitted[real]`). Two independent limiter instances
  sharing one Redis enforce a *shared* limit of 10 (an in-memory limiter would admit 20).
* Recovery: a 20-job backlog is re-sent once, then **0 re-sends across 10 further sweeps** until each
  job's exponential backoff (300 s, 600 s, 1200 s … cap 3600 s) elapses; sweeps are bounded
  (`RECOVERY_BATCH_SIZE`); jobs sent `QUEUED_REDISPATCH_MAX_ATTEMPTS` times without being claimed are
  dead-lettered visibly (conversation `failed`, never compliant).

## 5. Evaluator generalization (Priority 7) — hand-written sets, NOT production accuracy

**Read this first.** The datasets are written by the project author (`eval_data/*.jsonl`), are small, and
are not real call data or independently labelled. Intervals are Wilson 95%. `dev` was used while writing
rules. `holdout` was written *before* the rules and run once; two rule bugs were then fixed because of
its two misses, so its **post-fix number is contaminated** and the **first-run number is the clean one**
(saved in `docs/evaluator_eval_results_first_run.json`). `stress` is deliberately hard and was **never
tuned against**.

| Set | n (pos/neg) | Evaluator | Recall (95% CI) | FN | FP / FPR |
|---|---|---|---|---|---|
| dev | 39 (25/14) | heuristic | 1.00 (0.87–1.00) | 0 | 0 / 0.00 |
| dev | 39 | legacy v1 TF-IDF | 0.04 (0.01–0.20) | 24 | 0 / 0.00 |
| holdout, **first run (clean)** | 80 (47/33) | heuristic | **0.957 (0.86–0.99)** | 2 | 0 / 0.00 (0–0.10) |
| holdout, post-fix (contaminated) | 80 | heuristic | 1.00 (0.92–1.00) | 0 | 0 / 0.00 |
| holdout | 80 | legacy v1 TF-IDF | 0.00 (0–0.08) | 47 | 0 / 0.00 |
| **stress** (never tuned) | 30 (16/14) | heuristic | **0.00 (0–0.19)** | 16 | **1 / 0.07 (0.01–0.31)** |
| stress | 30 | legacy v1 TF-IDF | 0.00 | 16 | 0 / 0.00 |

What this shows, honestly:

* On simple lexical paraphrases the new evaluator is far better than the original (which almost never
  fired on unseen text: its top class probability, ~0.27, never reached the 0.42 threshold).
* It does **not** generalise to indirect, implied, code-switched (Hinglish) or reported-speech phrasing:
  **0 of 16** stress positives caught, and "competitors say they guarantee returns, but we are not
  allowed to" produced a **false positive**. The two first-run holdout misses were an abbreviation
  ("Mrs.") splitting a clause and the word "without" negating its own trigger.
* Confidence is a fixed per-rule heuristic capped at 0.80, **uncalibrated**; every demo finding says so
  in its explanation, and `evaluator_version` is stamped `…+demo-heuristic`.
* These are evaluator-only rates. End-to-end, the deterministic policy engine and the verifier also run;
  that combination was **not** measured on these sets.

## 6. Reproduce

```bash
python scripts/evaluate_evaluator.py                      # section 5 (writes docs/evaluator_eval_results.json)
BENCH_REDIS_URL=redis://localhost:6379/0 python scripts/benchmark.py   # sections 2-3 (SQLite + Redis)
TEST_POSTGRES_URL=postgresql+psycopg2://... TEST_REDIS_URL=redis://... pytest   # real PG/Redis tests
```

## 7. Not measured / known gaps

PostgreSQL end-to-end ingestion throughput; multi-node API + worker scaling; networked LLM/STT latency;
multi-region Redis; sustained soak tests; the Locust profile (`backend/tests/performance/locustfile.py`)
was not re-run. Capacity statements for 100,000 calls/day in `architecture.md` are arithmetic models, not
measurements.

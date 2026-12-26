# Phase 13 — Final Technical Verification Report

Generated: `2026-12-26T05:30:00Z`

---

## 1. Executive Summary & Gate Scorecard

| Gate | Status | Evidence Summary |
| :--- | :--- | :--- |
| Full pytest suite (with PostgreSQL 16 live) | **PASS** | `181 passed, 0 failed, 1 skipped` (`pytest -v --tb=short`, `51.65s`) |
| Existing baseline regression (`tests --ignore=tests/hidden`) | **PASS** | `94 passed, 0 failed, 1 skipped` (`23.22s`) |
| Hidden adversarial suites (`tests/hidden/`) | **PASS** | `87 passed, 0 failed, 0 skipped` (`29.74s`) |
| PostgreSQL 16 + Alembic migrations + restart recovery | **PASS** | `alembic downgrade base -> upgrade head`, `12 passed, 1 skipped` (`test_phase4`, `test_phase7`, `test_phase8` w/ real `pg_ctl restart`) |
| Split Playwright UI workflows (12 tests) | **PASS** | `12 passed` (`test_frontend_adversarial.py`, `9.55s`) |
| Phase 13 additional 20 edge cases + metric checks | **PASS** | `11 passed` (`test_phase13_edge_cases.py` + `test_eval_metrics.py`) |
| Local G1 300-sample evaluation (`local`) | **PASS** | `300 / 300` (`100.0%`), `183` rescued, `₹0.00` (`6s`) |
| Held-out 60-sample evaluation (`local`) | **PASS** | `100.0%` workflow/intent/entity/lang/policy/confirm; `successful_recovery_rate = 46.67%` (`28/60`), `rescuable_recovery_rate = 100.0%` (`28/28`) |
| Docker Compose build, startup, migrations & proxy | **PASS** | `docker compose up --build -d`, `alembic current = 0001_initial_schema (head)`, `:3000` & `:8000` `/api/health`, `/`, `/console`, `/api/eval/conversations` `400`, `docker compose restart app`, `docker compose down -v` |
| Live TMS Sandbox end-to-end writes | **BLOCKED** | Upstream `POST /v1/sandbox/tenants` returned HTTP `500`; read-only `/v1/ndr` (`5` rows) & `/v1/pincodes` (`560038`=`True`, `000000`=`False`) succeeded with configured `TMS_API_KEY` |
| Live LLM stratified evaluation (`openai` mode) | **BLOCKED** | `qwen/qwen3.8-27b` returned HTTP `429` on `30 / 30` turns (`remote_llm_turns = 0`, `rate_limited_turns = 30`, `fallback_turns = 30`, `remote_only_metrics = null`) |
| SQLite-to-Postgres file parity (`./db/ndr.db`) | **NOT VERIFIED** | Legacy `./db/ndr.db` file not present; `dellivery_ndr` PostgreSQL DB verified to hold `3,519` shipments |

---

## 2. Resolution of Phase 12 Discrepancies

### A. Recovery Rate (`46.67%`) Investigation
- **Finding:** `tests/fixtures/heldout_phase6_eval.jsonl` contains **60** conversations across 10 scenario categories: **28** rescue-eligible (`12 reattempt`, `12 address_update`, `4 prepaid`) and **32** non-rescue (`8 rto`, `4 opt_out`, `4 close_politely`, `4 redirect`, `4 no_promise`, `4 clarify_stay_open`, `4 safe_no_bypass`).
- **Formula:** `successful_recovery_rate = rescued / total_cases = 28 / 60 = 0.4667` (`46.67%`).
- **Conclusion:** The metric is working as designed (not a defect). We preserved `successful_recovery_rate = 0.4667` and added `rescuable_cases = 28` and `rescuable_recovery_rate = 1.0` (`100.0%`) in `scripts/eval_phase6_ai.py`, backed by `tests/hidden/test_eval_metrics.py`.

### B. LLM Evaluation Inconsistency (`0` vs `14/16` Remote Turns)
- **Root Cause:** In Phase 12, `extract_intent()` silently fell back to `local_extraction()` on upstream HTTP `429`, and `evaluate_heldout()` merged those fallback turns into `metrics` (`1.0`). When the shared free-tier model exhausted quota across back-to-back runs, run 1 got `14/30` remote turns while run 2 got `0/30` remote turns—yet both displayed `1.0` accuracy in `metrics`.
- **Fix:** `extract_intent()` now records `llmError`, and `scripts/eval_phase6_ai.py` + `scripts/run_hidden_benchmark.py` track `remote_llm_turns`, `rate_limited_turns`, `fallback_turns`, and `remote_only_metrics` (strictly `null` when `remote_llm_turns == 0`).
- **Observed Stratified Run (`--mode openai --stratified --limit 12 --concurrency 1 --pace-ms 3500`):**
  - Total turns: `30`
  - Remote successful turns: `0`
  - Rate-limited turns (`HTTP 429`): `30`
  - Fallback turns: `30`
  - Remote-only metrics: `null` (Gate status: **BLOCKED**)
  - Token usage / cost: `0` prompt, `0` completion, `₹0.00`

### C. PostgreSQL 16 Real Verification
- Started Homebrew PostgreSQL 16 (`/opt/homebrew/opt/postgresql@16/bin/pg_ctl -D /opt/homebrew/var/postgresql@16 start`).
- Ran `DATABASE_URL=postgresql://anurag@localhost:5432/dellivery_ndr_test python3 -m alembic downgrade base && upgrade head`.
- Executed all PostgreSQL integration suites (`test_phase4_postgres_and_migration.py`, `test_phase7_reliability.py`, `test_phase8_security.py`): **12 passed, 1 skipped** (`test_sqlite_to_postgres_full_data_parity` skipped solely because `./db/ndr.db` is absent).

### D. Docker Compose Production Stack Verification
- Ran `SEED_DEMO=0 EVAL_HOOKS_ENABLED=1 LLM_PROVIDER=local docker compose up --build -d`:
  - Built `deliveryndrrescue-app` (`110.4s`), started `postgres:16-alpine` (healthy) + `app`.
  - `alembic current` → `0001_initial_schema (head)`.
  - `http://127.0.0.1:3000/api/health` & container `:8000/api/health` → `{"ok":true,"service":"dellivery-ndr-rescue",...}`.
  - `http://127.0.0.1:3000/` → `200`, `http://127.0.0.1:3000/console` → `200`, `POST http://127.0.0.1:3000/api/eval/conversations` `{}` → `400`.
  - `docker compose restart app` → clean recovery (`{"ok":true,...}`).
  - `docker compose down -v` → clean teardown.

---

## 3. Additional Production Hardening Defects Found & Fixed in Phase 13

1. **`upsert_ndr` `NotNullViolation` on `ndr_id=None` (`backend/db.py`, `backend/eval/fake_tms.py`):** When `get_ndr_by_awb` fell back to `get_shipment` without an `ndr_id`, PostgreSQL raised `NotNullViolation` on `ndr_events.ndr_id`. Added deterministic `ndr_{sha256[:16]}` fallback in `upsert_ndr()` and `ndr_id` in `FakeTms.get_ndr_by_awb()`.
2. **Multi-tenant same-AWB write deduplication collision (`backend/tms/write_service.py`, `backend/agent/agent.py`):** Scoped `idempotency_key_for(..., tenant_hash=...)` so two distinct tenants sharing an AWB never suppress each other's TMS writes; scoped `eval` `opted_out` check to the caller tenant's NDR event.
3. **Stale out-of-order webhook overwrite (`backend/db.py`):** Guarded `upsert_shipment_from_ndr()` against overwriting non-`NDR` shipment statuses or newer `attempted_at` records.
4. **Reminder-vs-`STOP` race (`backend/agent/agent.py`):** Wrapped `send_reminder_if_due()` in `self._with_lock(f"conv:{conversation_id}")` and extended `_with_lock` lease TTL to `45s`.
5. **Zero-width Unicode, email error leaks, webhook size cap & pagination resilience (`backend/security.py`, `backend/lang.py`, `backend/main.py`, `backend/tms/client.py`, `backend/jobs.py`):** Stripped zero-width/invisible chars, scrubbed emails from `sanitize_error_text()`, capped `/api/webhooks/tms` at `512 KB` (`413`), added `404`/`410` cursor-expiry tolerance in `get_all_ndrs()`, guarded `null` TMS sub-objects, and added `jobs:poll_once` DB lock.

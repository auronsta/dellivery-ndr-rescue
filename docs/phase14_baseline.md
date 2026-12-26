# Phase 14 — Repository & Baseline Audit

Generated: `2026-12-26T11:15:00+05:30`  
Git HEAD: `08fed1d` (`main`, tracking `origin/main` at `https://github.com/auronsta/dellivery-ndr-rescue.git`)

---

## 1. Pre-Phase-14 Repository State

- **Committed baseline:** `08fed1d` (`docs: add walkthrough video MP4 and pitch deck PPTX to README`).
- **Uncommitted workspace changes from Phases 12–13:**
  - Modified backend modules: `backend/agent/{agent.py,extract.py,policy.py}`, `backend/{db.py,jobs.py,lang.py,main.py,mask.py,security.py}`, `backend/eval/fake_tms.py`, `backend/tms/{client.py,write_service.py}`.
  - Modified frontend pages: `src/app/console/{brands,conversations,conversations/[id],eval}/page.js`.
  - Modified tooling/tests: `requirements.txt`, `scripts/eval_phase6_ai.py`, `tests/test_phase2_unit_comprehensive.py`.
  - Untracked additions: `docs/hidden_benchmark_*.md`, `docs/phase13_*.md`, `reports/{hidden_benchmark_results,phase13_results}.json`, `scripts/run_hidden_benchmark.py`, `tests/hidden/` (18 test modules).
- **Phase 13 claimed metrics (verified against local logs):**
  - `181 passed, 0 failed, 1 skipped` (`pytest -v` with local PostgreSQL 16 running).
  - `87 passed` in `tests/hidden/` (including `12` Playwright tests and `11` Phase 13 edge-case/metric tests).
  - `300 / 300` G1 (`local` mode) and `60 / 60` Held-Out (`local` mode; `28 / 28` rescue-eligible, `28 / 60 = 46.67%` all-case recovery rate).
  - Docker Compose (`postgres:16-alpine` + `app`) built and booted cleanly.

---

## 2. Critical Findings & Gaps Identified in Task A Inspection

| # | Area | Finding / Defect | Phase 14 Action |
| :--- | :--- | :--- | :--- |
| 1 | **Multi-tenant data isolation (Task B)** | `shipments.awb` is a global primary key without `tenant_key_hash`. `get_shipment(awb)`, `upsert_shipment_from_ndr`, `mark_shipment_opted_out`, `list_timeline(awb)`, `list_writes(awb)`, and `list_ndrs_by_awb(awb)` do not scope by tenant. Even though official sandbox tenants receive tenant-prefixed AWBs (`pack/README.md`), identical AWBs across two tenants would collide in `shipments`, `timeline`, `ndr_events`, and `conversation_detail()`. | Migrate schema (`0002_tenant_isolation.py`) to composite `(tenant_key_hash, awb)` PK/FKs (preserving existing rows), and scope all repository/agent/serializer queries by `tenant_key_hash` (Task B). |
| 2 | **LLM retry & rate-limit handling (Task D)** | `backend/llm.py` (`chat()`) only attempts 2 calls (`range(1, 3)`), sleeps a flat `0.5s` on HTTP `429`/`5xx`, ignores `Retry-After` headers, marks `429` as `retryable=False`, and exposes no structured `provider_status`. Direct probe to `https://api.groq.com/openai/v1` (`qwen/qwen3.8-27b`) returned `200 OK`, showing live calls work when rate-limit retries respect `Retry-After` + backoff. | Add bounded exponential backoff + jitter, `Retry-After` parsing, `retryable=True` on `429`, max retry cap, and explicit provider status telemetry in `backend/llm.py`; run 4-language live verification (Task D). |
| 3 | **Live TMS write verification (Task C)** | `POST /v1/sandbox/tenants` returned HTTP `500` upstream in Phase 13, blocking `scripts/verify_tms_live.py`, while `GET /v1/ndr` and `GET /v1/pincodes` worked with the configured `.env` `TMS_API_KEY`. | Check `POST /v1/sandbox/tenants` once; if still `500`, run controlled `POST /v1/sandbox/ndr` + write-back + read-after-write verification using existing valid `TMS_API_KEY` (Task C). |
| 4 | **Missing SQLite snapshot (`test_sqlite_to_postgres_full_data_parity`)** | `./db/ndr.db` does not exist locally (removed after earlier migration to PostgreSQL `dellivery_ndr`, which currently holds `3,519` shipments). | Document exact state honestly without fabricating a snapshot; verify live Alembic round-trip, rollback, restart, and concurrent writes on PostgreSQL 16 (Task E). |
| 5 | **Documentation & release hygiene (Task K)** | `README.md` still cites outdated Phase 8 numbers (`94 passed`, `Live TMS Sandbox: Verified passing`), and no `LICENSE` file exists in the repository root. | Update `README.md`, add `LICENSE`, verify `.gitignore`/`.env.example` secret hygiene, and prepare clean commit/push (Task K). |
| 6 | **Background jobs / multi-worker & edge cases** | `backend/main.py` `/api/eval/conversations` error handler can return raw `psycopg` SQL error text on unexpected DB exceptions if unhandled; `backend/agent/policy.py` attachment/image messages need explicit verification. | Sanitize unexpected DB exceptions cleanly and add Task G adversarial coverage (Tasks F & G). |

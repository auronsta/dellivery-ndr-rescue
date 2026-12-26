# Architecture — Dellivery NDR Rescue

## 1. System Overview

```mermaid
flowchart LR
  TMS["Dellivery TMS API (30 rpm, 5xx, lost writes)"]
  Poll["AsyncIO Polling Worker (backend/jobs.py) + /api/webhooks/tms"]
  Next["Next.js Frontend UI (:3000) + /api/* Rewrite Proxy"]
  API["FastAPI Backend (:8000, backend/main.py)"]
  Orch["Agent Orchestrator (backend/agent/agent.py)"]
  Extract["Intent Extractor (backend/agent/extract.py w/ PII redaction)"]
  Policy["Deterministic Policy (backend/agent/policy.py)"]
  Templates["4-Language Templates (backend/agent/templates.py)"]
  Ledger["Idempotent Write Ledger (backend/tms/write_service.py)"]
  DB[("PostgreSQL 16 + SQLAlchemy 2.0 + Alembic<br/>(SQLite WAL + BEGIN IMMEDIATE fallback)")]

  Next -->|rewrites /api/:path*| API
  TMS -->|GET /v1/ndr| Poll
  Poll --> Orch
  API --> Orch
  Orch --> Extract
  Extract --> Policy
  Policy --> Templates
  Policy -->|confirmed write| Ledger
  Ledger -->|POST + Idempotency-Key| TMS
  Ledger -->|GET verify on lost response| TMS
  Orch --> DB
  Ledger --> DB
```

## 2. Core Design Decisions & Trade-offs

1. **Pure Separation: Next.js 16 Frontend (`:3000`) + Python/FastAPI Backend (`:8000`).**  
   All business logic, API routing, AI orchestration, TMS HTTP resilience, background jobs, and SQLAlchemy 2.0 database access run in Python (`uvicorn backend.main:app`). Node.js runs strictly to build and serve the React 19 UI (including Ops Console routes `/console`, `/console/shipments`, `/console/conversations`, `/console/eval`, `/console/brands`, `/console/help`, WCAG accessibility controls, and 4-language UI dictionary `src/lib/i18n.mjs`) and proxy `/api/:path*` to `BACKEND_URL`, keeping single-origin compatibility for browser sessions and evaluation callers with zero Node.js backend code.

2. **Containerized Production Boot (`Dockerfile`, `docker-compose.yml`, `Caddyfile`, `render.yaml`).**  
   `scripts/start.sh` ensures Alembic migrations (`alembic upgrade head` or `stamp head` for pre-existing tables) run before starting Uvicorn (`:8000`) and Next.js (`:3000`). [docker-compose.yml](docker-compose.yml) (targeted for Oracle Cloud Always Free ARM64/AMD servers with optional `caddy` auto-HTTPS via [Caddyfile](Caddyfile)) and [render.yaml](render.yaml) both run PostgreSQL 16 paired with a single app replica so `backend/jobs.py` background polling never duplicates.

3. **LLM for understanding, deterministic rules for action, templates for speech.**  
   Customer-facing commitments (dates, slots, addresses, prepaid links, RTO, opt-out) are never generated free-form by an LLM (`backend/agent/policy.py` + `backend/agent/templates.py`), preventing hallucinated discounts or refunds.

4. **Polling + Webhook (never webhook-only).**  
   `backend/jobs.py` runs FastAPI lifespan asyncio workers for startup crash-write recovery, initial ingest, periodic `/v1/ndr` polling, and reminder/handoff sweeps while `/api/webhooks/tms` accelerates ingestion when events arrive.

5. **Idempotent Write-Back with Multi-Process Locking & Lost-Response Recovery.**  
   - `backend/agent/agent.py` serializes conversation state transitions across threads/processes using `asyncio.Lock` + database-backed `db_locks`.
   - `backend/db.py` supports PostgreSQL (`psycopg` v3 connection pooling with `pool_pre_ping=True`, transactions + nested savepoints) and SQLite fallback (`PRAGMA busy_timeout=5000`, `WAL`, `foreign_keys=ON`, `BEGIN IMMEDIATE`).
   - `backend/models.py` and Alembic migrations (`0001_initial_schema.py`, `0002_tenant_isolation.py`) define the 14-table relational schema consistently across both dialects, with composite tenant isolation (`(tenant_key_hash, awb)` and `(tenant_key_hash, ndr_id)`).
   - Before dispatching any TMS mutation, `backend/tms/write_service.py` records `idem-{tenant_hash}-{awb}-{action}-{sha256(payload)[:16]}` (falling back to `idem-{awb}-{action}-...` when unscoped) and verifies via `GET /v1/shipments/{awb}` on retryable failures before marking `unknown`.

6. **Strict PII & Access Control Boundary.**  
   - `redact_for_llm()` masks phones, emails, pincodes, house numbers, and known names before any prompt leaves the server.
   - `POST /api/conversations/{id}/reveal` fails closed (`401`) when `OPS_API_TOKEN` is unset and logs every authorized access to `pii_audit`.
   - Customer chat URLs (`/c/[id]?t=...`) require per-conversation HMAC capability tokens (`backend/security.py`), enforcing `2000`-char limits, `20 req / 60s` IP rate limiting, CSRF/Origin validation, and `OPS_ALLOWED_BRANDS` scoping.

7. **Evaluation Isolation.**  
   `POST /api/eval/conversations` with `source='eval'` always fetches the NDR from TMS using the caller's `tms_api_key`, uses isolated `EVAL_HOOKS_ENABLED` gating, and is excluded from live metrics/queues (`COALESCE(source, 'api') != 'eval'`). Customer chat `/c/[id]` uses dedicated `/api/c/{id}` routes so disabling eval hooks does not affect customers.

## 3. Data Model (PostgreSQL / SQLAlchemy + Alembic, SQLite Rollback Compatible)

- `shipments` — latest TMS snapshot per `(tenant_key_hash, awb)` (`status`, `payment_mode`, `cod_amount`, address, customer fields, `opted_out`, `next_attempt_*`).
- `ndr_events` — ingested NDR records per `(tenant_key_hash, ndr_id)` (`awb`, `reason_code`, `attempt_no`, `attempted_at`, `raw`).
- `conversations` — tenant-scoped active/resolved chat state (`tenant_key_hash`, `status`, `language`, `source`, `pending_json`, `outcome_action`, `outcome_json`, `takeover_by`, `reminder_count`, LLM token & cost counters).
- `messages` — raw `text` + `masked_text` per turn (`sender`, `kind`, `meta`).
- `writes` — idempotent TMS write ledger (`idempotency_key` UNIQUE, `action`, `payload`, `status`: `pending|success|unknown|failed`, `attempts`, `last_error`).
- `timeline` — append-only per-shipment audit trail (`event`, `detail`, `source`, `at`).
- `brand_config`, `eval_runs`, `eval_results`, `webhook_events`, `schema_migrations`, `db_locks`, `pii_audit`, `meta`.

## 4. Ops Walkthrough Notes

- **Explaining a wrong reschedule to the ops head:** Pull up `/console/conversations/{id}` — inspect (1) customer messages + language detection, (2) `pending_json` confirmation turn, (3) `timeline` (`date_rejected`, `action_proposed`, `action_confirmed`, `tms_write_succeeded`), and (4) `writes` ledger (`idempotency_key`, `attempts`, `recovered`).
- **Week 1 rollout metrics to watch:** first-contact latency, reply rate by language & reason, pincode rejection rate, `unknown` write recovery rate, opt-out count, human takeover rate, wrong-reschedule escalations, median time to resolve, and measured ₹/rescued.

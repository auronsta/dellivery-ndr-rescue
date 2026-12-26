# Dellivery NDR Rescue

> **AI-powered COD Delivery Recovery Platform & Multilingual Operations Console**  
> Built by **Anurag Kumar Singh** — *AI FDE Engineer & Open Source Developer*  
> **Live Deployment (Incognito-Ready):** https://dellivery-ndr-rescue-jqd9.onrender.com · [Operations Console](https://dellivery-ndr-rescue-jqd9.onrender.com/console)

Dellivery ships cash-on-delivery (COD) orders for ~2,000 D2C brands, where **18% of COD shipments fail on the first attempt** (NDR) and turning a failure into a Return-to-Origin (RTO) costs **₹150–₹200**. **Dellivery NDR Rescue** ingests live NDR feeds and webhooks from Dellivery's Transport Management System (TMS), engages customers asynchronously in **English, Hinglish, Hindi, and Tamil**, enforces deterministic delivery/pincode/safety rules before confirmation, writes verified outcomes back to the TMS **idempotently**, and provides an accessible real-time Operations Console with audited human takeover.

---

## Key Capabilities & Hackathon Coverage

| Requirement | Capability | Implementation & Guardrails | Status |
| :--- | :--- | :--- | :--- |
| **M1** | **Discovery & Scoping** | Analysis of 2,000 pilot NDR events + 300 labeled conversations, baseline KPIs, and risk register (`docs/discovery.md`) | Done |
| **M2** | **Resilient TMS Client** | Async Python `HTTPX` client (`backend/tms/client.py`): rolling `30 req/min` limiter, `429 Retry-After`, `5xx` exponential backoff + jitter, pagination, `Idempotency-Key` (`backend/tms/write_service.py`) | Done |
| **M3** | **Multilingual AI Agent** | Understands `en`, `hinglish`, `hi` (Devanagari), and `ta` (Tamil); PII-redacted LLM intent extraction + deterministic fallback; confirm-before-write; IST `today..+3` no-Sunday validation; 1 reminder then ops handoff; polite abuse closure | Done |
| **M4** | **Idempotent Write-Back & Timeline** | Pre-write SQL transaction ledger (`writes` table), multi-process `db_locks`, lost-response `GET /v1/shipments/{awb}` reconciliation, and append-only `timeline` audit log | Done |
| **M5** | **Accessible Operations Console** | Next.js 16 responsive workspace (`/console`, `/shipments`, `/conversations`, `/eval`, `/brands`, `/help`), live DB metrics, search & filters, signed customer links (`/c/[id]?t=...`), human takeover/release, `A+`/`A-`/Zoom/High Contrast/4-language UI chrome | Done |
| **M6** | **Safety & Privacy** | `redact_for_llm()` PII masking before LLM & logs, zero discount/refund promises, fail-closed `401` audited PII reveal (`/reveal`), CSRF/Origin/`415` checks, `20 req/60s` rate limit, `STOP` TMS opt-out + suppression | Done |
| **G1** | **Evaluation Harness & Cost Tracking** | Replays 300 sample conversations (`backend/eval/run.py`) + 60 held-out multi-turn conversations (`scripts/eval_phase6_ai.py`) tracking `₹` cost per rescued shipment | Done |
| **G2** | **Per-Brand Policy Config** | Configurable brand `tone`, allowed actions, supported languages, signature (`/console/brands`), plus optional `OPS_ALLOWED_BRANDS` scoping | Done |
| **Bonus** | **Pincode, Native Scripts & Voice** | Live `GET /v1/pincodes/{pincode}` serviceability verification, native Hindi & Tamil script replies, and outbound voice escalation hook (`POST /api/conversations/{id}/voice`) | Done |

---

## Video Walkthrough & Presentation Deck

- **Full Narrated Video Walkthrough (`3m48s` · `1280×720` MP4 with Indian Male Voiceover):**  
  Introduces **Anurag Kumar Singh** (AI FDE & Open Source Developer), covers the COD NDR business problem, complete tech stack, live Chrome walkthrough (`/`, `/console`, Hindi/Tamil UI switch, Takeover/Release, live Customer Chat confirmation, `/console/eval`, `/console/brands`), core advantages, verified benchmarks, and Oracle Cloud deployment.  
  [Watch / Download Video Walkthrough](docs/media/Dellivery_NDR_Rescue_Walkthrough.mp4) · [Direct Raw MP4](https://github.com/auronsta/dellivery-ndr-rescue/raw/main/docs/media/Dellivery_NDR_Rescue_Walkthrough.mp4)
- **Presentation Deck (`7` Slides · Widescreen PPTX):**  
  [Download Pitch & Architecture Slides](docs/media/Dellivery_NDR_Rescue_Pitch.pptx) · [Direct Raw PPTX](https://github.com/auronsta/dellivery-ndr-rescue/raw/main/docs/media/Dellivery_NDR_Rescue_Pitch.pptx)

---

## Screenshots

### Desktop Platform & Operations Console (`1440×900`)

| Landing Page | Operations Overview |
| :---: | :---: |
| ![Landing Page](docs/screenshots/home_desktop.png) | ![Operations Overview](docs/screenshots/console_desktop.png) |

| Shipment Detail, Conversation & TMS Audit Timeline |
| :---: |
| ![Shipment Detail & Timeline](docs/screenshots/detail_desktop.png) |

### Mobile Console & Multilingual Web Chat (`390×844`)

| Mobile Operations Console | Customer Chat (English & Hindi) |
| :---: | :---: |
| ![Mobile Console](docs/screenshots/console_mobile.png) | ![Mobile Customer Chat](docs/screenshots/chat_mobile.png) |

---

## System Architecture

### 1. End-to-End Platform Flow

```mermaid
flowchart LR
  TMS["Dellivery TMS Sandbox (30 rpm, 5xx, lost writes)"]
  Poll["AsyncIO Workers (backend/jobs.py) & /api/webhooks/tms"]
  Next["Next.js 16 UI (:3000) & /api/* Rewrite Proxy"]
  API["FastAPI Backend (:8000, backend/main.py)"]
  Orch["Agent Orchestrator (backend/agent/agent.py)"]
  Extract["Intent Extractor (redact_for_llm + OpenAI/Local)"]
  Policy["Deterministic Policy (backend/agent/policy.py)"]
  Templates["4-Language Templates (EN/HI/Hinglish/TA)"]
  Ledger["Idempotent Write Ledger (backend/tms/write_service.py)"]
  PG[("PostgreSQL 16 + SQLAlchemy 2.0 + Alembic")]

  TMS -->|"GET /v1/ndr & webhooks"| Poll
  Poll --> Orch
  Next -->|"rewrites /api/:path*"| API
  API --> Orch
  Orch --> Extract
  Extract --> Policy
  Policy --> Templates
  Policy -->|"confirmed mutation"| Ledger
  Ledger -->|"POST + Idempotency-Key"| TMS
  Ledger -->|"GET verify on lost response"| TMS
  Orch --> PG
  Ledger --> PG
```

### 2. Customer Conversation & Lost-Response Reconciliation Sequence

```mermaid
sequenceDiagram
  autonumber
  participant C as Customer (Web Chat / Eval)
  participant UI as Next.js :3000 Proxy
  participant AG as FastAPI Agent :8000
  participant EX as Extract & PII Mask
  participant PL as Deterministic Policy
  participant WL as Write Ledger (PostgreSQL)
  participant TMS as Dellivery TMS

  C->>UI: Send reply (EN / HI / Hinglish / TA)
  UI->>AG: POST /api/c/{id}/messages or /api/eval/conversations/{id}/messages
  AG->>EX: redact_for_llm(text) -> detect intent & language
  EX-->>PL: structured intent + entities (masked PII tokens restored safely)
  PL-->>AG: validate IST date (no Sunday) / pincode (/v1/pincodes/{pin})
  AG-->>C: Confirm proposal saved in pending_json (no TMS write yet)
  C->>UI: Explicit confirmation ("Yes" / "Haan" / "ஆம்")
  UI->>AG: Handle confirmation inside asyncio.Lock + db_locks
  AG->>WL: BEGIN tx -> insert pending Idempotency-Key row
  WL->>TMS: POST /v1/shipments/{awb}/reattempt (or address/prepaid/rto)
  alt Network timeout / 5xx / lost HTTP response
    WL->>TMS: GET /v1/shipments/{awb}
    TMS-->>WL: Return actual applied state (REATTEMPT_SCHEDULED)
    WL-->>AG: Mark ledger success (recovered: true, zero duplicate POST)
  else HTTP 200 OK
    TMS-->>WL: Confirmed response
    WL-->>AG: Mark ledger success
  end
  AG-->>C: Verified confirmation message + append shipment timeline
```

### 3. Deterministic Safety & Decision State Machine

```mermaid
flowchart TD
  Msg["Inbound Customer Message"] --> Takeover{"Human takeover active?"}
  Takeover -->|"Yes"| QueueOps["Save message for Ops Desk, emit 0 bot replies"]
  Takeover -->|"No"| OptOutCheck{"Already opted_out or closed?"}
  OptOutCheck -->|"Opted Out"| Suppress["Return [] permanently (STOP enforced)"]
  OptOutCheck -->|"Active"| AbuseGate{"looks_abusive()?"}
  AbuseGate -->|"Yes (checked before STOP)"| ClosePolite["Close politely, no TMS write"]
  AbuseGate -->|"No"| StopGate{"is_stop_request()?"}
  StopGate -->|"Yes"| TmsOptOut["POST /opt-out -> lock opted_out=1"]
  StopGate -->|"No"| PromiseGate{"asks_for_promise()?"}
  PromiseGate -->|"Refund/Discount"| RefusePromise["Return no_promise guardrail reply"]
  PromiseGate -->|"Valid Request"| SlotPinCheck{"Valid IST Date (not Sunday) & Serviceable Pincode?"}
  SlotPinCheck -->|"Invalid / Missing"| Clarify["Ask specific follow-up, keep pending_json safe"]
  SlotPinCheck -->|"Valid + Confirmed"| Execute["Execute Idempotent Write + Timeline Event"]
```

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend** | Next.js `16.5.3` (App Router), React `19.3.1`, Tailwind CSS `4.3.5` (`@tailwindcss/postcss`), JS/TS |
| **Backend API & Workers** | Python, FastAPI, Uvicorn, Pydantic, HTTPX (async TMS & LLM client), in-process FastAPI lifespan `asyncio` jobs (`backend/jobs.py`) with `db_locks` |
| **Database & Migrations** | PostgreSQL `16` (`psycopg[binary]`), SQLAlchemy `2.0+`, Alembic (`0001_initial_schema`, `0002_tenant_isolation`), with SQLite (`WAL` + `BEGIN IMMEDIATE`) fallback |
| **AI Inference** | Configurable OpenAI-compatible provider (`LLM_PROVIDER=openai` e.g. OpenAI/Groq) + zero-cost deterministic fallback (`LLM_PROVIDER=local`) |
| **Testing & CI** | Pytest (`tests/`), `backend/eval/fake_tms.py`, GitHub Actions Docker Compose CI (`.github/workflows/docker-verify.yml`) |
| **Packaging & Deployment** | Multi-stage `Dockerfile` (`node:22-slim` -> `python:3.12-slim`), `docker-compose.yml`, Render Blueprint (`render.yaml`) |

---

## Project Layout

```text
.
├── alembic/                 # Alembic migration environment + 0001_initial_schema & 0002_tenant_isolation
├── backend/
│   ├── agent/               # agent.py (orchestrator), extract.py, policy.py, templates.py
│   ├── eval/                # fake_tms.py + 300-sample batch runner (run.py)
│   ├── tms/                 # client.py (HTTPX + backoff), rate_limit.py (30 rpm), write_service.py
│   ├── config.py            # Environment settings
│   ├── db.py                # SQLAlchemy 2.0 PostgreSQL / SQLite connection & transaction helpers
│   ├── jobs.py              # Asyncio NDR polling, reminders, handoffs & lost-write repair
│   ├── lang.py              # Language detection (en, hi, ta, hinglish)
│   ├── llm.py               # OpenAI-compatible async client & INR cost telemetry
│   ├── main.py              # FastAPI app & all /api/* route handlers
│   ├── mask.py              # PII redaction before LLM prompts, logs, and API responses
│   ├── metrics.py           # Live KPI computation (source='eval' strictly isolated)
│   ├── models.py            # 14-table SQLAlchemy schema
│   ├── security.py          # OPS_API_TOKEN, brand RBAC, CSRF/Origin, HMAC chat tokens, rate limits
│   └── serialize.py         # Safe response serializers (masked ops & minimal customer views)
├── data/                    # 300 sample customer conversations for G1 eval & /console/eval
├── docs/                    # discovery.md, evaluation.md, testing.md, walkthrough.md
├── pack/                    # Dellivery pilot brief, kickoff transcript, and 2,000 NDR events
├── scripts/                 # start.sh, dev.sh, migrate_verify_db.py, eval_harness.py, eval_phase6_ai.py, seed_demo.py, verify_tms_live.py
├── src/
│   ├── app/                 # /, /console/*, /c/[id]
│   ├── components/          # ConsoleWorkspace, TopHeader (A11y + Lang), Sidebar, Icons, Illustrations
│   └── lib/i18n.mjs         # 4-language UI dictionary (EN / HI / Hinglish / TA)
├── tests/                   # Pytest unit, contract, PostgreSQL, TMS fault, reliability & security suites
├── Dockerfile               # Two-stage production container with /api/health check
├── docker-compose.yml       # PostgreSQL 16 + Single-replica App (+ optional Caddy HTTPS profile)
├── Caddyfile                # Automatic HTTPS reverse proxy for Oracle Cloud / VPS domains
└── render.yaml              # Optional Render Blueprint (Docker + managed PostgreSQL 16)
```

---

## Quick Start

### Option 1 — Local Development (PostgreSQL + FastAPI + Next.js)

```bash
git clone https://github.com/auronsta/dellivery-ndr-rescue.git
cd dellivery-ndr-rescue
cp .env.example .env
# Edit .env with DATABASE_URL, TMS_API_KEY, and optional LLM_API_KEY / OPS_API_TOKEN

pip install -r requirements.txt
npm install
python3 -m alembic upgrade head

npm test          # Runs pytest -v
npm run build     # Builds production Next.js UI
npm start         # Boots FastAPI (:8000) + Next.js (:3000)
```

### Option 2 — Docker Compose (Recommended Clean Stack)

```bash
cp .env.example .env
docker compose up --build -d
```

- **Ops Console:** `http://localhost:3000/console`
- **Shipments / Conversations / Analytics / Brand Settings / Help:** `/console/shipments`, `/console/conversations`, `/console/conversations/{id}`, `/console/eval`, `/console/brands`, `/console/help`
- **Customer Web Chat:** `http://localhost:3000/c/{conversation_id}?t={chat_token}`
- **Health Check:** `http://localhost:3000/api/health`

### Option 3 — Oracle Cloud Always Free Server (OCI Ubuntu ARM64 / AMD)

The multi-stage [Dockerfile](Dockerfile) (`node:22-slim`, `python:3.12-slim`) and `postgres:16-alpine` support both **ARM64 (Ampere A1 Free Tier)** and **x86_64** natively.

1. **Open OCI Firewall & VM Ports:**
   - In **OCI Console -> Virtual Cloud Networks -> Security List -> Ingress Rules**, allow TCP `80`, `443` (and `3000` if testing without reverse proxy) from `0.0.0.0/0`.
   - On the Ubuntu VM, install Docker Engine + Compose and open `iptables`:
     ```bash
     sudo apt-get update && sudo apt-get install -y docker.io docker-compose-plugin git curl
     sudo systemctl enable --now docker
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
     sudo netfilter-persistent save || true
     ```
2. **Clone & Configure `.env`:**
   ```bash
   git clone https://github.com/auronsta/dellivery-ndr-rescue.git
   cd dellivery-ndr-rescue
   cp .env.example .env
   # Set TMS_API_KEY, LLM_PROVIDER/LLM_API_KEY, SESSION_SECRET, EVAL_HOOKS_ENABLED=1
   # For HTTPS with Caddy, set SITE_ADDRESS=your-domain-or-duckdns.org
   ```
3. **Launch Stack (PostgreSQL 16 + FastAPI/Next.js + Caddy Auto-HTTPS):**
   ```bash
   sudo docker compose --profile https up --build -d
   # Or without HTTPS reverse proxy (port 3000 direct):
   # sudo docker compose up --build -d
   ```
4. **Verify Public Deployment:**
   ```bash
   curl -sf https://<your-domain>/api/health
   ```

*(Alternatively, [render.yaml](render.yaml) provides a 1-click Render Blueprint with `numInstances: 1` and managed PostgreSQL 16.)*

---

## Environment Variables (`.env.example`)

| Variable | Purpose | Default / Example |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL connection string (`file:./db/ndr.db` SQLite fallback supported) | `postgresql://postgres:postgres@localhost:5432/dellivery_ndr` |
| `TMS_BASE_URL` | Dellivery TMS Sandbox API root | `https://d2fx6o52qv8n2b.cloudfront.net` |
| `TMS_API_KEY` | Bearer key minted via `POST /v1/sandbox/tenants` | *(set locally)* |
| `LLM_PROVIDER` | `openai` (any OpenAI-compatible API) or `local` deterministic mode | `local` |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | Remote model endpoint, key, and model ID | `https://api.openai.com/v1` / `gpt-4o-mini` |
| `EVAL_HOOKS_ENABLED` | Enables `/api/eval/conversations*` grading hooks (`1` = on, `0` = 404) | `1` |
| `OPS_API_TOKEN` | Optional operator auth token (`POST /reveal` always fails closed `401` if unset) | *(empty for open incognito demo)* |
| `SESSION_SECRET` | HMAC signing secret for customer `/c/{id}?t=` capability tokens | *(auto-generated fallback persisted in DB)* |
| `OPS_ALLOWED_BRANDS` | Optional comma-separated brand RBAC scope for operators | *(all brands)* |
| `VOICE_WEBHOOK_URL` | Optional telephony webhook (`empty` logs simulated voice timeline events) | *(empty)* |
| `BACKEND_PORT` / `BACKEND_URL` | Internal FastAPI port & Next.js rewrite target | `8000` / `http://127.0.0.1:8000` |

---

## Mandatory API & Evaluation Contracts

- `POST /api/eval/conversations`  
  Request: `{"awb": "SHIPMENT_AWB", "tms_api_key": "TMS_KEY"}`  
  Response: `{"conversation_id": "...", "messages": [{"text": "..."}]}`  
  Reads the shipment NDR directly from the TMS sandbox with the supplied `tms_api_key`, tags `source='eval'` so live metrics stay clean, and initiates the matching language opener.
- `POST /api/eval/conversations/{id}/messages`  
  Request: `{"text": "Customer reply"}`  
  Response: `{"messages": [{"text": "..."}]}` — blocks until validation and any TMS write-back (including lost-response `GET` verification) complete.

**Test Logins & Pilot Access Modes:**

| Access Surface | Mode / Credentials | Behavior in Incognito Browser |
| :--- | :--- | :--- |
| **Ops Console (`/console`) — Pilot Demo (Default)** | No login required when `OPS_API_TOKEN` is unset | Opens directly in incognito with masked customer PII; raw PII unlock (`POST /api/conversations/{id}/reveal`) stays fail-closed (`401`). |
| **Ops Console (`/console`) — Authenticated Operator** | Set `OPS_API_TOKEN=<your-secret>` in `.env` and sign in via the Console token modal (or `Authorization: Bearer <OPS_API_TOKEN>` / `x-ops-token` header) | Required for all operator routes, brand RBAC (`OPS_ALLOWED_BRANDS`), and audited raw PII reveal. |
| **Customer Web Chat (`/c/{id}?t=...`)** | HMAC-signed per-conversation URL token generated cleanly per conversation | No account login needed; scoped strictly to that single conversation `id`. |
| **Automated Evaluation API (`/api/eval/*`)** | Request-level `{"awb": "...", "tms_api_key": "..."}` | Stateless per-tenant TMS credentials validated on each call. |

---

## Verification & Evaluation Summary

- **Pytest Regression (`python3 -m pytest -v` with PostgreSQL 16):** **`190 passed, 1 skipped, 0 failed`** (includes `96` hidden adversarial tests, `12/12` Playwright console workflows, multi-tenant composite `(tenant_key_hash, awb)` isolation, security/PII redaction, and `Retry-After` fail-fast tests; `test_sqlite_to_postgres_full_data_parity` skips cleanly when no legacy local `db/ndr.db` snapshot exists).
- **TMS Sandbox Status:**
  - **Live Reads / Pagination / Pincode / Invalid-Key Auth (`401`):** Verified **PASS** against `https://d2fx6o52qv8n2b.cloudfront.net` (`total=2000` open NDRs, `560038` serviceable, `000000` unserviceable).
  - **Live Sandbox Writes (`POST /v1/sandbox/tenants`, `POST /v1/sandbox/ndr`):** **BLOCKED** as of Phase 14 verification due to upstream `HTTP 500 INTERNAL` on the hosted CloudFront sandbox; all 5 mutation paths (`reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`), idempotency keys, `30 req/min` throttling, `429 Retry-After`, and lost-response `GET` reconciliation pass under fault-injected/deterministic tests (`test_phase5_tms_integration.py`, `test_tms_failures.py`, `test_idempotency.py`).
- **Live LLM Provider (`groq` `qwen/qwen3.8-27b`):** **PASS (`30 / 30` live remote turns)** across `en`, `hi`, `hinglish`, and `ta` (`100.0%` intent, entity, language, structured-output, workflow, policy, and confirmation accuracy; `0%` hallucination; `17,671` prompt + `2,349` completion tokens; **`₹0.3003`/rescued**); [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py) also enforces `Retry-After` backoff and fail-fast fallback (`x-should-retry: false`) under free-tier RPD/TPM exhaustion.
- **G1 Batch Eval (`scripts/eval_harness.py --limit 300 --mode local`):** **`300 / 300 (100.0%)`** across `en`, `hinglish`, `hi`, and `ta` — **`183` rescued**, `0` failures, `₹0.00`/rescue in `local` mode (`run_1a2b0ed77e4`).
- **Held-Out Multi-Turn AI Eval (`scripts/eval_phase6_ai.py --mode local`):** **`60 / 60 (100.0%)`** workflow, policy compliance, and confirmation correctness across `en`, `hi`, `hinglish`, and `ta` (`0.0%` hallucination; **`28 / 28 = 100.0%`** rescue-eligible recovery, **`28 / 60 = 46.67%`** all-case recovery including intentional RTO/STOP/abuse cases).
- **Local Docker Compose E2E (`docker compose up --build -d`):** Verified `10/10` production stack checks including `0002_tenant_isolation (head)`, Next.js `:3000` -> FastAPI `:8000` proxy, `/api/eval/*`, and PostgreSQL persistence across `docker compose restart app`. CI workflow ([docker-verify.yml](.github/workflows/docker-verify.yml)) validates fresh builds on push.

### Known Limitations

- Upstream Dellivery sandbox provisioning/factory endpoints (`POST /v1/sandbox/tenants` and `POST /v1/sandbox/ndr`) intermittently return `HTTP 500`, blocking fresh live mutation creation until restored.
- Live Groq `qwen/qwen3.8-27b` inference is bounded by daily free-tier RPD quotas (`100 RPD`); deterministic fallback preserves conversation accuracy cleanly under quota exhaustion.
- Public cloud HTTPS deployment requires provisioning a host (e.g. OCI Free Tier / Render) with `SITE_ADDRESS` and valid `TMS_API_KEY` / `LLM_API_KEY`.

---

## Documentation, License & Author

- **Core Guides:** [Discovery Note](docs/discovery.md) · [Architecture](ARCHITECTURE.md) · [Evaluation Report](docs/evaluation.md) · [Testing Matrix](docs/testing.md) · [Walkthrough Prep](docs/walkthrough.md)
- **License:** [MIT License](LICENSE)
### Author & AI Usage Log

- **Author:** **Anurag Kumar Singh** — *AI Forward Deployed Engineer (FDE) & Open Source Developer*
- **AI Usage Log:**
  - *Initial scaffolding & UI implementation:* Next.js 16 App Router pages, WCAG accessibility controls, and 4-language UI dictionary (`en`, `hi`, `hinglish`, `ta`).
  - *Backend & database migration:* FastAPI orchestrator, SQLAlchemy 2.0 14-table models, Alembic `0001_initial_schema` & `0002_tenant_isolation` composite multi-tenant isolation, and PostgreSQL/SQLite persistence.
  - *Adversarial hardening & verification:* Test-suite authoring, edge-case triage across multilingual datasets, `Retry-After`/quota fail-fast LLM guardrails, and Docker Compose/CI workflows. All business policies, IST date/Sunday constraints, pincode serviceability verification, `STOP`/abuse ordering, PII masking, and idempotent write-backs are enforced deterministically and verified in Python tests.

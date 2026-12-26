# Phase 14 — Docker Compose & Production Deployment Verification

**Date:** 2026-12-26

## 1. Local Docker Compose End-to-End Verification (`10/10 Checks PASSED`)

All 10 production stack verification checks were executed against [Dockerfile](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/Dockerfile) (`node:22-slim` -> `python:3.12-slim`) and [docker-compose.yml](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/docker-compose.yml) (`postgres:16-alpine` + single-replica `app`):

| Check | Command / Target | Observed Result | Status |
| --- | --- | --- | --- |
| 1. Docker image build | `docker compose up --build -d` | Image `deliveryndrrescue-app` built in `6.0s` | **PASS** |
| 2. Service startup | `docker compose ps` | `postgres` healthy (`5.7s`), `app` healthy (`0.0.0.0:3000->3000/tcp`) | **PASS** |
| 3. PostgreSQL initialization | `postgres:16-alpine` healthcheck | `pg_isready` passing cleanly on internal Docker network | **PASS** |
| 4. Alembic migration | `docker compose exec -T app alembic current` | `0002_tenant_isolation (head)` applied on clean PostgreSQL | **PASS** |
| 5. Backend health check | `GET http://127.0.0.1:8000/api/health` (in container) | HTTP `200`, `{"ok":true,"service":"dellivery-ndr-rescue",...}` | **PASS** |
| 6. Frontend health check | `GET http://127.0.0.1:3000/` | HTTP `200`, rendered Next.js HTML (`30,197` bytes) | **PASS** |
| 7. Frontend-to-backend proxy | `GET http://127.0.0.1:3000/api/health` | HTTP `200`, proxied FastAPI JSON cleanly | **PASS** |
| 8. Evaluation API (`/api/eval/*`) | `POST /api/eval/conversations` + `POST .../messages` on live AWB `DLV17BE100000` | Exact keys `['conversation_id', 'messages']` and `['messages']`; `1` reply returned | **PASS** |
| 9. Container restart | `docker compose restart app` + `GET /api/health` | Clean recovery (`"conversations": 100, "contacted": 100`) | **PASS** |
| 10. Post-restart DB persistence | `GET /api/conversations/{id}` after restart | `PERSISTED_MSGS_AFTER_RESTART: 3` preserved in PostgreSQL volume (`pg_data`), cleaned up via `docker compose down -v` | **PASS** |

## 2. Public Deployment Status & Provisioning Runbook

- **Public HTTPS URL Status:** **NOT DEPLOYED / NOT VERIFIED LOCALLY.** No live public cloud URL was provisioned during this local workspace verification; CI verification ([docker-verify.yml](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/.github/workflows/docker-verify.yml)) validates the full Docker stack in GitHub Actions (`0002_tenant_isolation (head)` supported).
- **Production Hosting Requirements (Single-Replica `numInstances: 1`):**
  1. **Database:** Provision PostgreSQL 16 (via `postgres:16-alpine` in `docker-compose.yml` or managed PostgreSQL on Render/OCI).
  2. **Environment Variables:** Set `DATABASE_URL`, `TMS_BASE_URL`, `TMS_API_KEY`, `LLM_PROVIDER`/`LLM_API_KEY`/`LLM_MODEL` (or `local`), `SESSION_SECRET` (random 32+ byte hex), `OPS_API_TOKEN` (required for `/reveal` PII unlock), `EVAL_HOOKS_ENABLED=1`, and `SITE_ADDRESS` (if enabling Caddy HTTPS). Never prefix server secrets with `NEXT_PUBLIC_`.
  3. **Migration & Startup:** Container runs `python3 -m alembic upgrade head && bash scripts/start.sh` (FastAPI/Uvicorn `:8000` + Next.js `:3000`).
  4. **HTTPS Setup:** Run `docker compose --profile https up --build -d` using [Caddyfile](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/Caddyfile) with ports `80`/`443` open, or deploy via [render.yaml](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/render.yaml).
  5. **Health Probes:** `GET /api/health` returning HTTP `200` with `{"ok": true, ...}`.

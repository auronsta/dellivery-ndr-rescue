# Phase 13 — Remaining Production Risks & Operational Recommendations

1. **External LLM Provider Rate Limiting (`HTTP 429`):**
   - The configured model (`qwen/qwen3.8-27b`) returned `HTTP 429` on `30 / 30` turns even at `3.5s` pacing during Phase 13 verification.
   - **Impact:** Live semantic parsing falls back to deterministic `local_extraction()` (which passes structured/semi-structured benchmarks `300/300` and `60/60`, but cannot handle arbitrary unseen colloquial phrasing or pure Romanized Tamil without an active LLM).
   - **Mitigation:** Provision a dedicated paid API key/quota or secondary fallback model before hackathon live judging.

2. **External TMS Sandbox Tenant Provisioning (`HTTP 500`):**
   - `POST /v1/sandbox/tenants` on `https://d2fx6o52qv8n2b.cloudfront.net` returned `HTTP 500` across retries, blocking automated fresh-tenant write verification (`scripts/verify_tms_live.py`).
   - Read-only `/v1/ndr` and `/v1/pincodes/{pin}` probes using the pre-provisioned `TMS_API_KEY` succeeded.
   - **Mitigation:** Re-run `python3 scripts/verify_tms_live.py` once the upstream sandbox tenant endpoint recovers, or test live writes against a dedicated evaluation tenant key.

3. **Multi-Tenant `shipments` Primary Key (`awb`):**
   - Phase 13 isolated `writes` idempotency keys (`tenant_hash`) and `eval` opt-out checks per tenant, preventing cross-tenant write suppression. However, the `shipments` table primary key remains `awb` alone (`alembic/versions/0001_initial_schema.py`), so in a true multi-tenant SaaS deployment where different tenants reuse identical AWBs concurrently, `shipments` should be keyed on `(tms_key_hash, awb)` via a future schema migration.

4. **Single-Replica In-Process Rate Limiter & Pincode Cache:**
   - `backend/security.py` (`_rate_buckets`) and `Agent.pincode_cache` are stored in process memory. This is safe for the configured single-replica deployment (`docker-compose.yml`, `render.yaml`), and `poll_once`/`conv:{id}` use PostgreSQL `db_locks`, but horizontal scaling to multiple API containers will require moving `_rate_buckets` and `pincode_cache` to Redis.

5. **Legacy SQLite Snapshot Parity Test Skipped:**
   - `test_sqlite_to_postgres_full_data_parity` skipped because `./db/ndr.db` was removed after earlier migration (`dellivery_ndr` PostgreSQL holds `3,519` shipments). Re-running with a reference SQLite snapshot restores that parity check.

# Phase 14 — Remaining Risks & External Limitations

**Date:** 2026-12-26

1. **Upstream TMS Sandbox Mutation Endpoints Failing (`HTTP 500`) — External Blocker:**  
   Live `POST /v1/sandbox/tenants` and `POST /v1/sandbox/ndr` on `https://d2fx6o52qv8n2b.cloudfront.net` return HTTP `500 INTERNAL` (re-probed `2026-12-26T11:34+05:30`). Live reads (`total=2000`), pincode checks (`560038=true`, `000000=false`), and `401` auth rejection pass, and all 5 write paths (`reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`) pass deterministic/fault-injected tests, but fresh live mutation writes on CloudFront remain **blocked** until upstream recovers.

2. **Groq Free-Tier Throughput Bounds (`8,000 TPM` / `100 RPD`):**  
   Live `qwen/qwen3.8-27b` inference passed **`30/30` (`100%`)** at paced evaluation (`5s`/turn), consuming `~30` of `100` daily requests on the active key (`~69` RPD remaining). Unpaced parallel evaluation bursts exceeding `8,000 TPM` or exhausting daily RPD cleanly trigger `Retry-After` backoff or fail-fast local deterministic fallback.

3. **No Live Public HTTPS Endpoint Provisioned Yet:**  
   Docker Compose builds and passes end-to-end persistence checks locally (`http://127.0.0.1:3000`) and via GitHub Actions CI ([docker-verify.yml](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/.github/workflows/docker-verify.yml)), but no remote OCI/Render public HTTPS URL has been provisioned from this workstation.

4. **Single-Replica Scheduler Design (`numInstances: 1`):**  
   FastAPI runs background poll/reminder/repair loops in-process guarded by PostgreSQL `db_locks` and atomic `claim_reminder` updates (`docker-compose.yml`, `render.yaml`).

5. **Legacy SQLite Snapshot Absent (`db/ndr.db`):**  
   `test_sqlite_to_postgres_full_data_parity` skips cleanly (`1 skipped`) because the pre-migration SQLite snapshot no longer exists in the workspace. Existing PostgreSQL data (`3,820` shipments) upgraded cleanly through `0002_tenant_isolation (head)`.

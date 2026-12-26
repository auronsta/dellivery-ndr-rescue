# Phase 14 — Remaining Risks & External Limitations

**Date:** 2026-12-26

1. **Upstream TMS Sandbox Mutation Endpoints Failing (`HTTP 500`) — External Blocker:**  
   Live `POST /v1/sandbox/tenants` and `POST /v1/sandbox/ndr` on `https://d2fx6o52qv8n2b.cloudfront.net` return HTTP `500 INTERNAL`. During live judging, if Dellivery restores the sandbox backend, all 5 mutation paths are ready and tested via deterministic mocks (`reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`), but live mutation confirmation remains **unverified against the remote CloudFront server** until upstream recovers.

2. **Groq Free-Tier Daily Quota (`100 RPD` Exhausted) — External Blocker:**  
   `qwen/qwen3.8-27b` on the configured Groq key returns HTTP `429` (`x-ratelimit-remaining-requests: 0`, `x-should-retry: false`, `retry-after: 864s`). While [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py) now fails fast so the multilingual local parser handles requests cleanly without stalling, true remote LLM accuracy on unseen phrasings beyond the deterministic parser requires a funded/non-exhausted API key.

3. **No Live Public HTTPS Endpoint Provisioned Yet:**  
   Docker Compose builds and passes end-to-end persistence checks locally (`http://127.0.0.1:3000`) and via GitHub Actions CI ([docker-verify.yml](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/.github/workflows/docker-verify.yml)), but no permanent OCI/Render public URL has been provisioned for unattended remote grading.

4. **Single-Replica Scheduler Design (`numInstances: 1`):**  
   FastAPI runs background poll/reminder/repair loops in-process guarded by PostgreSQL `db_locks` and atomic `claim_reminder` updates. Multi-replica horizontal scaling works safely for HTTP requests and DB locks, though single-replica deployment (`docker-compose.yml`, `render.yaml`) avoids redundant polling overhead.

5. **Legacy SQLite Snapshot Absent (`db/ndr.db`):**  
   `test_sqlite_to_postgres_full_data_parity` skips cleanly (`1 skipped`) because the pre-migration SQLite snapshot no longer exists in the workspace. Existing PostgreSQL data (`3,820` shipments) upgraded cleanly through `0002_tenant_isolation (head)`.

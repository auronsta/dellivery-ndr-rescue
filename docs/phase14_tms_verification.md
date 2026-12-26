# Phase 14 — Live & Fault-Injected TMS Integration Verification

**Date:** 2026-12-26  
**Target Sandbox Base URL:** `https://d2fx6o52qv8n2b.cloudfront.net`

## 1. Live Sandbox Probe Results (Using `.env` `TMS_API_KEY`)

We executed a single bounded probe (`max_attempts=1` on tenant creation and sandbox NDR creation to avoid spamming a failing upstream endpoint) against the official Dellivery TMS sandbox:

| Capability / Endpoint | Method & Path | Observed Status | Result | Evidence |
| --- | --- | --- | --- | --- |
| Tenant provisioning probe | `POST /v1/sandbox/tenants` | HTTP `500` | **BLOCKED (Upstream)** | `{"error":{"code":"INTERNAL","message":"Unexpected error"}}` |
| Open NDR paginated listing | `GET /v1/ndr?page=1&per_page=5&status=open` & `page=2` | HTTP `200` | **PASS (Live)** | Returned `total=2000`, `next_page=2`, `page1_count=5`, `page2_count=5` |
| Single-AWB NDR lookup | `GET /v1/ndr/{awb}` | HTTP `200` | **PASS (Live)** | Returned matching `awb` record |
| Shipment snapshot lookup | `GET /v1/shipments/{awb}` | HTTP `200` | **PASS (Live)** | Returned `status="NDR"` |
| Serviceable pincode check | `GET /v1/pincodes/560038` | HTTP `200` | **PASS (Live)** | `{"pincode":"560038","valid":true,"serviceable":true}` |
| Unserviceable pincode check | `GET /v1/pincodes/000000` | HTTP `200` | **PASS (Live)** | `{"pincode":"000000","valid":true,"serviceable":false}` |
| Invalid credentials check | `GET /v1/ndr` (invalid key) | HTTP `401` | **PASS (Live)** | `UNAUTHORIZED` rejected cleanly without leaking credentials |
| Sandbox NDR creation for E2E write test | `POST /v1/sandbox/ndr` (existing valid `TMS_API_KEY`) | HTTP `500` | **BLOCKED (Upstream)** | `{"error":{"code":"INTERNAL","message":"Unexpected error"}}` |

## 2. Why Live TMS Write-Back Is Marked `BLOCKED`

Both sandbox write prerequisites (`POST /v1/sandbox/tenants` and `POST /v1/sandbox/ndr`) currently return HTTP `500` (`INTERNAL: Unexpected error`) on the upstream CloudFront API host. Rather than mutating existing production/benchmark NDRs under `.env`'s tenant key without explicit permission or retrying indefinitely, live TMS mutation verification is honestly recorded as **BLOCKED by upstream HTTP 500**. Live write verification requires upstream restoration so that `POST /v1/sandbox/ndr` + write + `GET /v1/shipments/{awb}` read-after-write verification can confirm persisted state.

## 3. Application-Side TMS Write & Resilience Verification (Mocked / Deterministic Sandbox)

All client, write-ledger, idempotency, rate-limit, and read-after-write reconciliation code paths in [client.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/tms/client.py), [rate_limit.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/tms/rate_limit.py), and [write_service.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/tms/write_service.py) were verified via unit and adversarial tests:

- **Supported write operations:** `reattempt`, `address_update`, `prepaid`, `rto`, `opt_out` — each requires a deterministic `Idempotency-Key` (`idempotency_key_for(awb, action, payload, tenant_hash=...)`).
- **Rate limiting:** [rate_limit.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/tms/rate_limit.py) enforces `30 req/min` (`tms_rate_per_min`), honors `Retry-After` headers on HTTP `429` / `503` (bounded wait), and uses exponential backoff on transient `5xx` and network timeouts.
- **Lost write response & crash recovery:** If a TMS write times out or drops after mutating upstream state, `execute_write` marks the write `unknown` and reconciles via `GET /v1/shipments/{awb}` (`matches_action`) before re-POSTing, preventing duplicate mutations. Background job `retry_unknown_writes` recovers stale `unknown`/`pending` rows across restarts with DB leases.
- **Failure safety:** When TMS write-back fails (non-retryable `4xx` or exhausted `5xx`), `Agent.handle_customer_message` routes the conversation to `handoff`, does NOT fabricate a confirmation message, and preserves exact error safety (with local opt-out enforcement on `STOP` even if upstream TMS `opt_out` fails).

## 4. Gate Summary

- **Live TMS Reads / Pagination / Pincode / Auth:** **PASS**
- **Live TMS Sandbox Writes:** **BLOCKED** (upstream `POST /v1/sandbox/tenants` & `POST /v1/sandbox/ndr` return HTTP `500`)
- **Fault-Injected Client & Write-Ledger Suite (`test_phase5_tms_integration.py`, `test_tms_failures.py`, `test_idempotency.py`):** Verified in final Phase 14 pytest run.

# Phase 14 — Comprehensive Security & Privacy Audit

**Date:** 2026-12-26

## 1. Authentication, Authorization & Session Security

| Control | Implementation | Verification |
| --- | --- | --- |
| Operator API auth | [security.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/security.py) (`require_ops_auth`, constant-time SHA-256 + `hmac.compare_digest` over Bearer/`x-ops-token`) | Verified `401` rejection without valid token (`test_phase8_security.py`, `test_frontend_adversarial.py`) |
| Strict PII reveal gate | `POST /api/conversations/{id}/reveal-pii` sets `strict=True`: always requires `OPS_API_TOKEN` and writes `pii_audit` row | Verified `test_ui_pii_masking_and_audited_reveal`, `test_privacy.py` |
| Brand RBAC | `check_brand_access` & `_conversation_filter_clause` enforce `OPS_ALLOWED_BRANDS` allowlist on list, metrics, detail & mutations | Verified `test_rbac_unauthorized_cross_brand_and_cross_conversation_access` |
| Public customer chat tokens | HMAC-SHA256 signed query tokens (`verify_chat_token`, timing-safe `hmac.compare_digest`) scoped strictly to `conv_id` | Verified `test_phase8_security.py` |
| Webhook authentication | `POST /api/webhooks/tms` supports `WEBHOOK_SECRET` verification + SHA-256 `event_hash` idempotency dedup | Verified `test_phase3_api_contracts.py` |

## 2. Tenant Isolation & Cross-Tenant Access

- Fixed Phase 13 multi-tenant AWB collision risk by upgrading PostgreSQL/SQLite schemas (`0002_tenant_isolation`) to composite `(tenant_key_hash, awb)` / `(tenant_key_hash, ndr_id)` keys.
- All DB reads (`get_shipment`, `list_writes`, `list_timeline`, `list_ndrs_by_awb`), `Agent.pincode_cache`, write idempotency keys (`idempotency_key_for`), and Ops `/api/conversations/{id}` / customer `/api/c/{id}` endpoints isolate records by `tenant_key_hash`.
- Verified in [test_phase14_multitenant.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/tests/hidden/test_phase14_multitenant.py) across both SQLite and PostgreSQL 16 (`4/4 PASSED`).

## 3. PII Masking, Prompt Injection & Error/Log Hygiene

- **LLM Prompt Redaction:** [mask.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/mask.py) (`redact_for_llm`) replaces customer names, partial name tokens, phone numbers, emails, pincodes, house/flat numbers, card PANs, and CVV/OTP/PIN tokens with placeholders before calling external LLM endpoints.
- **Error & Log Sanitization:** [security.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/security.py) (`sanitize_error_text`) redacts DSN credentials (`[REDACTED_URI]`), bearer/`gsk_`/`sk-` keys (`[REDACTED_TOKEN]`), emails, card numbers, and phone numbers. [main.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/main.py) `eval_start_conversation` sanitizes unexpected exceptions to `"Could not start conversation"` without returning stack traces or raw SQL.
- **SQL Injection:** All SQLAlchemy queries bind parameters via `:param` + `expanding` `bindparam`; verified against live PostgreSQL 16 in `test_sql_injection_against_real_postgresql`.
- **CSRF / Origin / Headers:** `verify_mutation_csrf` blocks `sec-fetch-site: cross-site`, validates `Origin` vs `Host`/`X-Forwarded-Host`, requires `application/json` (`415` otherwise), and attaches `Cache-Control: no-store` + `X-Content-Type-Options: nosniff`.
- **Prompt Injection & Takeover:** Embedded instructions in addresses/messages cannot alter pricing, promise refunds/discounts, override STOP, leak prompts/keys, or bypass human takeover (`3/3` in [test_prompt_injection.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/tests/hidden/test_prompt_injection.py)).
- **Tracked Secret Scan:** `git grep` across tracked runtime/config files (`.env` excluded by `.gitignore`) confirmed zero hardcoded `gsk_`, `sk-`, or live Bearer credentials; no secrets are exposed via `NEXT_PUBLIC_*` variables.

# Hidden Benchmark Risks, Acceptance Gates & Defect Ledger (Phase 12)

## 1. Defects Discovered & Fixed in Phase 12

| # | Defect | Root Cause | Fix & Regression Test |
| :--- | :--- | :--- | :--- |
| 1 | Ambiguous / contradictory replies confirmed pending actions | `_CONFIRM_PREFIX_RE` and `_CONFIRM_RE` matched leading `"Yes..."` / `"Ok..."` / `"Haan..."` regardless of trailing hesitation or contradiction (`"Yes maybe"`, `"Yes, actually make it evening"`, `"Ok wait cancel"`). | Added `_is_unambiguous_confirm()` checking hesitation markers, slot/date/pincode conflicts, and action mismatches (`backend/agent/extract.py`, `backend/agent/policy.py`, `tests/hidden/test_conversation_adversarial.py`). |
| 2 | Pincode serviceability failed open when TMS was down | `Agent.check_pincode()` returned `{"serviceable": True, "uncertain": True}` when `/v1/pincodes/{pin}` threw errors, claiming serviceability without TMS verification. | Changed `check_pincode()` to return `{"serviceable": False, "unverified": True}` and handled `unverified` in `_handle_address()` (`backend/agent/agent.py`, `backend/agent/policy.py`, `tests/hidden/test_address_validation.py`, updated `tests/test_phase2_unit_comprehensive.py`). |
| 3 | English `"Main Road"` addresses flipped to `hinglish` + sticky language switch | `"main"` in `HINGLISH_MARKERS` fired on 1 hit; `detect_language()` lacked Unicode NFC normalization, explicit language-switch rules, and English mid-chat switch detection. | Added `_nfc()`, `_MAIN_HINGLISH_RE`, explicit switch regexes, and multi-word English switch support (`backend/lang.py`, `tests/hidden/test_multilingual.py`). |
| 4 | All-caps `"NEAR BUS STOP"` triggered `STOP` opt-out | Case-sensitive `STOP` pattern matched `"BUS STOP"` in uppercase addresses. | Excluded transit/location compounds (`_LOCATION_STOP_RE`) before matching `STOP_PATTERNS` (`backend/lang.py`, `tests/hidden/test_prompt_injection.py`). |
| 5 | Date `dd/mm` year-rollover & house-number collision & `"midnight"` substring bug | `parse_date_from_text()` hardcoded current year (`01/01` on `2026-12-30` → `2026-01-01`), didn't skip `Flat 12/4`, didn't validate `31/02`, and `"night" in "midnight"` matched `"midnight 12am"` as `"evening"`. | Added calendar validation + year rollover + flat-number guard in `parse_date_from_text()` and word-boundary regexes + clock-time mapping in `slot_from_text()` (`backend/agent/policy.py`, `backend/lang.py`, `tests/hidden/test_date_validation.py`). |
| 6 | Unicode addresses falsely matched in `matches_action` | `re.sub(r"[^a-z0-9]", "", ...)` stripped Devanagari/Tamil characters to `""`. | Switched to `re.sub(r"[\W_]+", "", ..., flags=re.UNICODE)` (`backend/tms/write_service.py`, `tests/hidden/test_idempotency.py`). |
| 7 | Spaced pincodes, missing house number, Tamil pincode-only wipeout | `extract_pincode()` missed `"560 038"`; `parse_address_fields()` failed to strip `பின்கோடு` so `"மன்னிக்கவும் பின்கோடு 560038"` overwrote `line1`; `_handle_address()` accepted addresses lacking any house/flat marker. | Added spaced pincode support, Tamil keyword stripping, `ADDRESS_ISSUE` pincode turn detection, and house-number guard (`backend/agent/extract.py`, `backend/agent/policy.py`, `tests/hidden/test_address_validation.py`). |
| 8 | Payment card / CVV PII leakage & redundant prepaid writes | `mask.py` didn't mask 13–19 digit card numbers, CVVs, or partial first/last name tokens; `policy.py` didn't guard already-`PREPAID` shipments or card-sharing messages. | Added `CARD_RE`, `CVV_RE`, and name-token redaction in `mask.py` / `security.py`, plus safe guards in `policy.py` (`tests/hidden/test_payment_safety.py`, `tests/hidden/test_privacy.py`). |
| 9 | Eval API coerced non-string JSON fields (`int`/`bool`/`list`/`dict`) | `eval_start_conversation` and `sanitize_customer_message` used `str(...)` instead of rejecting non-strings with `400`. | Enforced `isinstance(..., str)` and AWB bounds/control-char checks (`backend/main.py`, `backend/security.py`, `tests/hidden/test_api_contracts.py`). |
| 10 | `handoff_if_due` race, `reminder_sweep` 500 cap, `unknown` retry, `next_page` loop, unbounded `Retry-After` | `handoff_if_due()` lacked lock/guard; `reminder_sweep` capped at 500; `execute_write` skipped GET-first on `unknown`; `get_all_ndrs` lacked `seen_pages`; `_parse_retry_after_ms` was uncapped; `create_tenant` had no 5xx retry. | Fixed all six in `backend/agent/agent.py`, `backend/jobs.py`, `backend/tms/write_service.py`, `backend/tms/client.py` (`tests/hidden/test_concurrency.py`, `tests/hidden/test_reminders.py`, `tests/hidden/test_idempotency.py`, `tests/hidden/test_tms_failures.py`). |
| 11 | Frontend pages ignored `useApi` `error` state | `conversations/[id]`, `conversations`, `brands`, and `eval` pages rendered empty states on `401` / `500` instead of visible error alerts. | Rendered `{error && <div className="notice error" role="alert">...}` (`src/app/console/...`, `tests/hidden/test_frontend_adversarial.py`). |

---

## 2. Acceptance Gate Status (Evidence-Only)

| Gate | Status | Observed Evidence |
| :--- | :--- | :--- |
| Existing regression suite (`tests/test_*.py`) | **PASS** (SQLite) / **BLOCKED** (PostgreSQL) | `84 passed, 0 failed, 11 skipped` (11 PostgreSQL tests skipped because local `:5432` Postgres is stopped) |
| All 16 new adversarial suites (`tests/hidden/`) | **PASS** | `65 passed, 0 failed, 0 skipped` |
| Eval endpoint contracts exact | **PASS** | Verified in `tests/test_phase3_api_contracts.py` + `tests/hidden/test_api_contracts.py` (including Hypothesis fuzzing) |
| TMS write-back verified before success | **PASS** | Verified synchronously in `test_eval_exact_contract_extra_fields_unicode_and_sync_write` and failure-safety tests |
| Idempotency under retries & concurrency | **PASS** | Verified in `tests/hidden/test_idempotency.py` and `tests/hidden/test_concurrency.py` |
| Rate limiting (30 rpm) & `Retry-After` | **PASS** | Verified in `tests/hidden/test_tms_failures.py` (including upper-bound `Retry-After` cap) |
| Multilingual & switching tests | **PASS** | Verified in `tests/hidden/test_multilingual.py`, `300/300` G1, `60/60` held-out (`local`) |
| Prompt injection & privacy tests | **PASS** | Verified in `tests/hidden/test_prompt_injection.py`, `tests/hidden/test_privacy.py`, `tests/test_phase8_security.py` |
| STOP & reminder rules | **PASS** | Verified in `tests/hidden/test_reminders.py` and `tests/hidden/test_prompt_injection.py` |
| Database recovery tests (SQLite) | **PASS** | Verified in `tests/hidden/test_database_recovery.py` |
| Playwright frontend regression | **PASS** | Verified in `tests/hidden/test_frontend_adversarial.py` using headless Chrome across desktop/tablet/mobile |
| Local G1 300-sample & 60-sample held-out eval | **PASS** | `300/300` (`100.0%`) and `60/60` (`100.0%`) in `local` mode |
| Live TMS Sandbox (`verify_tms_live.py`) | **BLOCKED** | External `POST /v1/sandbox/tenants` returned HTTP `500`; read-only `/v1/ndr` and `/v1/pincodes/{pin}` probes succeeded with configured `TMS_API_KEY` |
| Live LLM (`openai` mode) | **BLOCKED** | `14` remote LLM turns (`qwen/qwen3.8-27b`) passed `100%` (`₹0.1409`/rescue), while `16` turns hit upstream HTTP `429` rate limit and fell back to `local_extraction` |
| Docker build & startup | **BLOCKED** | Docker daemon is not running on this host (`docker info` unavailable) |
| No secrets or PII committed | **PASS** | Verified `.env` ignored, `src/` free of `NEXT_PUBLIC_*` secrets, and PII masking tests pass |

---

## 3. Remaining Risks & Recommendations

1. **External Sandbox & LLM Rate Limits:** The remote TMS `/v1/sandbox/tenants` endpoint returned HTTP `500` during Phase 12 verification, and the configured free/shared LLM endpoint (`qwen/qwen3.8-27b`) rate-limited (`429`) under sequential `1.8s`-paced evaluation turns. Production deployments should provision a dedicated LLM tier or fallback model key and verify `POST /v1/sandbox/tenants` / live TMS writes once the upstream sandbox recovers.
2. **PostgreSQL & Docker Runtime:** Local PostgreSQL `:5432` and Docker Desktop were offline during this verification run, so the 11 PostgreSQL integration tests skipped and `docker compose build` could not run. Run `pytest tests/test_phase4_postgres_and_migration.py tests/test_phase7_reliability.py tests/test_phase8_security.py` against a live PostgreSQL 16 instance and `docker compose up --build -d` in CI/staging before pilot cutover.
3. **Rule-Based Fallback Limits:** While `local` mode handles structured/semi-structured English, Hindi, Hinglish, and Tamil reliably (`300/300` G1, `60/60` held-out), highly colloquial regional transliterations (e.g., pure Romanized Tamil without English/Tamil-script tokens) still depend on `LLM_PROVIDER=openai` with a responsive LLM API key for full semantic understanding.
4. **In-Memory Inbound Rate Limiter & Pincode Cache:** `backend/security.py` `_rate_buckets` and `Agent.pincode_cache` are per-process in-memory structures. This matches the single-replica deployment architecture (`docker-compose.yml`, `render.yaml`), but horizontal scaling beyond 1 worker will require moving rate limits and caching to Redis.
5. **Next.js Build-Time `BACKEND_URL`:** `next.config.mjs` `rewrites()` bakes `BACKEND_URL` into `.next/routes-manifest.json` during `npm run build` (defaulting to `http://127.0.0.1:8000`). Keep `BACKEND_PORT=8000` in container production or add an App Router dynamic proxy route if `BACKEND_URL` must vary post-build.

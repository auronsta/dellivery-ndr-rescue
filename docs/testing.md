# Testing Matrix — Dellivery NDR Rescue

Run all automated tests and verification suites:

```bash
pytest -v                              # or `npm test` (95 tests across Phases 2–8)
python3 scripts/verify_tms_live.py     # live TMS sandbox (M2) integration verification
LLM_PROVIDER=local DATABASE_URL=file:./db/eval.db python3 scripts/eval_harness.py --limit 300 --mode local
python3 scripts/eval_phase6_ai.py --mode local
docker compose up --build -d           # verified via GitHub Actions (.github/workflows/docker-verify.yml)
```

## Coverage Across All 24 Required Scenarios

| # | Scenario | Verified By |
| :--- | :--- | :--- |
| 1 | Correct NDR retrieval | `tests/test_api_and_security.py`, live TMS E2E |
| 2 | Failure-reason detection | `tests/test_workflows.py`, G1 eval (`300/300`) |
| 3 | English conversation | `tests/test_workflows.py`, G1 eval (`94/94`) |
| 4 | Hindi conversation | `tests/test_workflows.py`, live TMS E2E, G1 eval (`69/69`) |
| 5 | Hinglish conversation | `tests/test_policy.py`, G1 eval (`88/88`) |
| 6 | Tamil conversation | `tests/test_policy.py`, G1 eval (`49/49`) |
| 7 | Wrong address correction | `tests/test_policy.py`, live TMS E2E, G1 eval (`55/55`) |
| 8 | Pincode validation (bad format + unserviceable) | `tests/test_policy.py`, `tests/test_tms_and_writes.py` |
| 9 | Re-attempt scheduling | `tests/test_policy.py`, live TMS E2E |
| 10 | Prepaid conversion | `tests/test_tms_and_writes.py`, live TMS E2E |
| 11 | RTO confirmation | `tests/test_workflows.py`, live TMS E2E, G1 eval (`26/26`) |
| 12 | Customer refusal | `tests/test_workflows.py`, G1 eval |
| 13 | Abusive messages (incl. containing `"stop"`) | `tests/test_mask_and_lang.py`, `tests/test_policy.py` |
| 14 | `STOP` opt-out + post-opt-out suppression | `tests/test_policy.py`, `tests/test_workflows.py` |
| 15 | Single reminder delivery & suppression rules | `tests/test_workflows.py` |
| 16 | Human takeover pause, ops reply, resume | `tests/test_workflows.py` |
| 17 | Duplicate webhook events (`ndr_id` & hash dedupe) | `tests/test_api_and_security.py`, `tests/test_workflows.py` |
| 18 | TMS rate limiting (30 req/min token bucket) | `tests/test_tms_and_writes.py` |
| 19 | TMS random 500 errors + retry/backoff | `tests/test_tms_and_writes.py` |
| 20 | Lost write responses (`GET` reconciliation) | `tests/test_tms_and_writes.py` |
| 21 | Duplicate write prevention (`Idempotency-Key` + `db_locks`) | `tests/test_tms_and_writes.py`, `tests/test_concurrency_and_migrations.py` |
| 22 | Invalid delivery dates (past & >3 days ahead) | `tests/test_policy.py` |
| 23 | Sunday reschedule prevention | `tests/test_policy.py` |
| 24 | Both evaluation endpoints (`/api/eval/*`) | `tests/test_api_and_security.py`, live `:3000` -> `:8000` proxy E2E |

Additional security & reliability checks:
- PII masking (plain/`+91`/spaced/dashed phones, emails, pincodes, house numbers, names) in `tests/test_mask_and_lang.py`.
- Strict fail-closed `/reveal`, operator auth (`OPS_API_TOKEN`), CSRF/Origin/`415` checks, HMAC `?t=` tokens, `OPS_ALLOWED_BRANDS`, and `20 req/60s` rate limiting in `tests/test_api_and_security.py` and `tests/test_phase8_security.py`.
- Multi-process `BEGIN IMMEDIATE` + PostgreSQL 16 schema/migration/concurrency parity in `tests/test_concurrency_and_migrations.py`, `tests/test_phase4_postgres_and_migration.py`, and `tests/test_phase7_reliability.py`.
- `"I am free tomorrow morning"` does not false-positive as a discount/freebie demand (`tests/test_mask_and_lang.py`).

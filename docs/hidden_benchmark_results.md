# Hidden Benchmark Results — Dellivery NDR Rescue (Phase 12)

Generated at: `2026-12-26T05:29:49.683Z`

## 1. Existing Baseline Regression Results

- **Suite:** `pytest tests --ignore=tests/hidden -q`
- **Status:** **PASS** (`94 passed`, `0 failed`, `1 skipped` in `23.22s`)
  - *Note on skipped tests:* `1` PostgreSQL-specific tests skip cleanly when local PostgreSQL `:5432` is stopped.

## 2. New Adversarial Test Results (`tests/hidden/`)

- **Suite:** `pytest tests/hidden -q`
- **Status:** **PASS** (`87 passed`, `0 failed`, `0 skipped` in `29.74s`)

### Focused Adversarial Sub-Suites

| Sub-Suite | Status | Passed | Failed | Skipped | Elapsed (s) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| API Contracts (Baseline + Hidden) | **PASS** | 7 | 0 | 0 | 3.31 |
| TMS Mocked Failures & Idempotency | **PASS** | 23 | 0 | 0 | 1.4 |
| Playwright Frontend Adversarial | **PASS** | 12 | 0 | 0 | 9.55 |

## 3. Local Evaluation Harnesses (Unaltered Datasets)

- **G1 300-Sample Local Eval:** **PASS** — `300/300` (`100.0%`), rescued `183`, cost `₹0.00` (`16.45s`)
- **Phase 6 Held-Out 60-Sample Local Eval:** **PASS** — workflow accuracy `100.0%`, policy compliance `100.0%`, confirmation correctness `100.0%` (`3.64s`)

## 4. Live External Verification (Separated from Mocked/Local)

- **Live TMS Sandbox (`verify_tms_live.py`):** **BLOCKED**
- **Live LLM Stratified Held-Out (`openai` mode):** **NOT VERIFIED**
- **Docker Build & Startup:** **PASS**

## 5. Unverified / Blocked Items

- **PostgreSQL Parity & Restart Suite:** `BLOCKED` — 1 PostgreSQL tests skipped because local PostgreSQL :5432 is not running
- **Live TMS Sandbox:** `BLOCKED` — Remote TMS sandbox POST /v1/sandbox/tenants returned HTTP 500; live write suite blocked while read/pincode probes succeeded
- **Live LLM Stratified:** `NOT VERIFIED` — Skipped unless --live-llm or --all is passed

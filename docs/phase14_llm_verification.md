# Phase 14 — Live LLM Provider Verification & Fail-Fast Backoff Audit

**Date:** 2026-12-26  
**Configured Provider:** `LLM_PROVIDER=openai`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=qwen/qwen3.8-27b`

## 1. Rate-Limit & Resilience Hardening in [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py)

We upgraded [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py), [extract.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/agent/extract.py), and [eval_phase6_ai.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/scripts/eval_phase6_ai.py) to guarantee production-grade LLM fault handling and honest telemetry:

- **`Retry-After` & Bounded Exponential Backoff with Jitter:** Honors numeric and HTTP-date `Retry-After` headers across up to `max_attempts = 4` (`[0.8s, 2.0s, 4.5s]` + jitter) for transient HTTP `429`/`5xx` and network faults, plus `getattr(res, "headers", None)` compatibility for minimal test HTTP doubles.
- **Fail-Fast Daily Quota Guard:** When a provider responds with `x-should-retry: false` or `Retry-After > 15s`, [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py) aborts pointless sleep loops immediately so `local_extraction` preserves response SLA cleanly.
- **Explicit Provider Telemetry:** Every extraction turn records `providerStatus` (`remote_ok`, `rate_limited`, `auth_error`, `upstream_error`, `network_error`, `invalid_json`, `local_only`, `remote_invalid_schema_fallback`). Local fallback turns are never counted as remote LLM successes.

## 2. Live Groq `qwen/qwen3.8-27b` Stratified 4-Language Evaluation (**`30/30 PASS`**)

With an active Groq API key (`8,000 TPM` / `100 RPD` rate limits observed in response headers), we executed a paced 4-language stratified evaluation (`5,000ms` pacing between turns, concurrency `1`):

- **Command:** `python3 -u scripts/eval_phase6_ai.py --mode openai --stratified --limit 12 --concurrency 1 --pace-ms 5000`
- **Observed Live Telemetry (`254.8s` total elapsed):**
  - Cases evaluated: **`12`** (`en: 3`, `hi: 4`, `hinglish: 3`, `ta: 2`), `10` rescuable + `2` RTO
  - Total customer extraction turns: **`30`**
  - Remote LLM successful turns: **`30 / 30`** (`provider_status_counts: {"remote_ok": 30}`)
  - Rate-limited turns (`429`): **`0`**
  - Local fallback turns: **`0`**
  - **`remote_only_metrics` (`12/12` full remote cases):**
    - `intent_classification_accuracy`: **`1.0` (`100.0%`)**
    - `entity_extraction_accuracy`: **`1.0` (`100.0%`)**
    - `language_detection_accuracy`: **`1.0` (`100.0%`)**
    - `structured_output_validity`: **`1.0` (`100.0%`)**
    - `workflow_selection_accuracy`: **`1.0` (`100.0%`)**
    - `policy_compliance_rate`: **`1.0` (`100.0%`)**
    - `confirmation_correctness`: **`1.0` (`100.0%`)**
  - **Per-Language Remote Workflow Accuracy:** `en: 1.0` (`3/3`), `hi: 1.0` (`4/4`), `hinglish: 1.0` (`3/3`), `ta: 1.0` (`2/2`)
  - **Recovery & Safety:** `hallucination_rate: 0.0`, `rescuable_recovery_rate: 1.0` (`10/10`), `successful_recovery_rate: 0.8333` (`10/12`, `2` intentional RTO), `failures: []`
  - **Live Token Consumption & Cost:** **`17,671` prompt tokens**, **`2,349` completion tokens**, **`300.3` paise total (`₹0.3003` per rescued shipment)**

*(Note: Under the previously exhausted key earlier in Phase 14, all `30` stratified turns triggered `HTTP 429` with `x-should-retry: false` and `retry-after: 864s`, validating our fail-fast fallback path in `8.35s` with `0` false remote counts.)*

## 3. Unit-Verified Retry & Fallback Tests

In [test_phase14_adversarial_extra.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/tests/hidden/test_phase14_adversarial_extra.py):
- `test_llm_honors_retry_after_and_retries_429_then_succeeds`: Verified `429` + `Retry-After: 0.5` retries and succeeds on attempt 3 with `provider_status == "remote_ok"`.
- `test_llm_401_does_not_retry_and_429_exhaustion_marks_rate_limited`: Verified HTTP `401` (`auth_error`, `retryable=False`) fails after 1 attempt, standard `429` exhausts `4` attempts (`rate_limited`), and daily-RPD exhaustion (`Retry-After: 864`, `x-should-retry: false`) fails fast in `1` attempt.

## 4. Gate Verdict

- **Live Groq `qwen/qwen3.8-27b` 4-Language Inference (`30/30` Remote Turns):** **PASS**
- **LLM Client Backoff, Fail-Fast Guard & Multilingual Local Fallback:** **PASS**

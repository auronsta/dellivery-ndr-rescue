# Phase 14 — Live LLM Provider Verification & Fail-Fast Backoff Audit

**Date:** 2026-12-26  
**Configured Provider:** `LLM_PROVIDER=openai`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=qwen/qwen3.8-27b`

## 1. Rate-Limit & Resilience Hardening in [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py)

We upgraded [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py), [extract.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/agent/extract.py), and [eval_phase6_ai.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/scripts/eval_phase6_ai.py) to guarantee production-grade LLM fault handling and honest telemetry:

- **`Retry-After` & Bounded Exponential Backoff with Jitter:** Honors numeric and HTTP-date `Retry-After` headers across up to `max_attempts = 4` (`[0.8s, 2.0s, 4.5s]` + jitter) for transient HTTP `429`/`5xx` and network faults.
- **Fail-Fast Daily Quota Guard:** When a provider responds with `x-should-retry: false` or `Retry-After > 15s` (for example Groq's `Retry-After: 864`), [llm.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/backend/llm.py) aborts pointless sleep loops immediately so the conversation orchestrator falls back to `local_extraction` within ~300ms instead of stalling customer turns.
- **Explicit Provider Telemetry:** Every extraction turn records `providerStatus` (`remote_ok`, `rate_limited`, `auth_error`, `upstream_error`, `network_error`, `invalid_json`, `local_only`, `remote_invalid_schema_fallback`). Local fallback turns are never counted as remote LLM successes (`remote_only_metrics: null` when `remote_llm_turns == 0`).

## 2. Live Groq `qwen/qwen3.8-27b` Probe & Stratified Evaluation

- **Direct Provider Probe Result:** `HTTP 429` (`x-should-retry: false`, `retry-after: 864`, `x-ratelimit-limit-requests: 100`, `x-ratelimit-remaining-requests: 0`, `x-ratelimit-reset-requests: 24h0m0s`) — the configured Groq key's daily RPD quota (`100/100`) on `qwen/qwen3.8-27b` is exhausted.
- **Stratified 4-Language Evaluation Command:**
  `python3 -u scripts/eval_phase6_ai.py --mode openai --stratified --limit 12 --concurrency 1`
- **Observed Telemetry (`8.35s` total elapsed):**
  - Cases evaluated: `12` (`en: 3`, `hi: 4`, `hinglish: 3`, `ta: 2`), `10` rescuable + `2` RTO
  - Total customer extraction turns: **`30`**
  - Remote LLM successful turns: **`0`**
  - Rate-limited turns (`429`): **`30`** (`provider_status_counts: {"rate_limited": 30}`)
  - Local deterministic fallback turns: **`30`**
  - `remote_only_metrics`: **`null`**
  - Token consumption & remote spend: **`0` prompt tokens, `0` completion tokens, ₹`0.00`**
  - Fallback-path scores across all 4 languages (`en`, `hi`, `hinglish`, `ta`): `100%` intent, entity, language, structured-output, workflow, policy compliance, and confirmation correctness (`0%` hallucination, `10/10 = 100%` rescuable recovery).

## 3. Unit-Verified Retry & Fallback Tests

In [test_phase14_adversarial_extra.py](file:///Users/anurag/Desktop/Delivery%20NDR%20Rescue/tests/hidden/test_phase14_adversarial_extra.py):
- `test_llm_honors_retry_after_and_retries_429_then_succeeds`: Verified `429` + `Retry-After: 0.5` retries and succeeds on attempt 3 with `provider_status == "remote_ok"`.
- `test_llm_401_does_not_retry_and_429_exhaustion_marks_rate_limited`: Verified HTTP `401` (`auth_error`, `retryable=False`) fails after 1 attempt, standard `429` exhausts `4` attempts (`rate_limited`), and daily-RPD exhaustion (`Retry-After: 864`, `x-should-retry: false`) fails fast in `1` attempt.

## 4. Gate Verdict

- **Live Groq `qwen/qwen3.8-27b` Inference:** **BLOCKED** (upstream HTTP `429` daily RPD limit `100/100` exhausted).
- **LLM Client Backoff, Fail-Fast Guard & Multilingual Local Fallback:** **PASS**

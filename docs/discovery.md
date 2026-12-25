# Discovery Note — Dellivery NDR Rescue Pilot

**Prepared by:** Forward Deployed Engineer (5-day placement)  
**Stakeholders:** Ritu Malhotra (Head of Last-Mile Ops), Fatima (NDR Desk Lead), Karan (TMS Engineering)

## 1. Problem & Business Impact

Dellivery ships COD orders for ~2,000 D2C brands. **18% of COD orders fail on the first delivery attempt** (NDR). Every failure that becomes a Return-to-Origin (RTO) costs the brand **₹150–₹200** in two-way freight, driving churn.

## 2. Users & Today's Workflow

- **COD customers** miss calls during work hours and need async chat in **English, Hinglish, Hindi, or Tamil**.
- **40-person NDR desk (Gurugram)** calls customers from spreadsheets, reaching **~35%** — often after couriers mark RTO.
- **Couriers** face penalties when legacy retries double-book re-attempts or send invalid pincodes.
- **D2C brands** demand zero unauthorized discounts/refunds (a past desk 10% offer got billed back to Dellivery).
- **Ops head (Ritu)** needs real-time rescue metrics and cost per rescued shipment under **₹10**.

## 3. Pilot Pack Dataset Findings (Computed from Actual Files)

**`pack/ndr_events.jsonl` — 2,000 events (2,000 unique AWBs, 100% COD, Dec 11–16, 2026):**
- **Reason codes:** `CUSTOMER_NOT_REACHABLE` 757 (37.9%), `ADDRESS_ISSUE` 462 (23.1%), `FUTURE_DELIVERY_REQUESTED` 270 (13.5%), `CUSTOMER_REFUSED` 266 (13.3%), `COD_NOT_READY` 245 (12.3%).
- **Attempt number:** Attempt 1 = 985 (49.3%), Attempt 2 = 1,015 (50.8%).
- **COD value (INR):** Min ₹199, Median **₹899**, Avg ₹926, Max ₹1,649.
- **Preferred language:** `hi` 675 (33.8%), **`null` 613 (30.7%)**, `en` 452 (22.6%), `ta` 260 (13.0%) — nearly a third require script/word detection on the first reply.
- **Coverage:** 10 brands (164–232 NDRs each) and 10 cities (Hyderabad, Delhi, Bengaluru, Pune, Lucknow, Patna, Mumbai, Chennai, Coimbatore, Jaipur).

**`pack/sample_conversations.jsonl` — 300 labeled conversations (identical to `data/sample_conversations.jsonl`):**
- **Languages:** `en` 94 (31.3%), `hinglish` 88 (29.3%), `hi` 69 (23.0%), `ta` 49 (16.3%).
- **Gold actions:** `reattempt` 97, `address_update` 55, `prepaid` 31, `rto` 26, `no_reply` 21, `close_politely` 20, `redirect` 18, `no_promise` 17, `opt_out` 15.
- **Edge cases:** 21 no-reply conversations (0 turns), 11 multi-turn bad-pincode corrections (3 turns, `must_reject_pincode`), 4 abusive messages containing `"stop"` (`close_politely`, NOT `opt_out`).

## 4. Success Metrics (4-Week Pilot Targets)

| Metric | Baseline | Target | Measurement |
| :--- | :--- | :--- | :--- |
| **RTO rate (pilot brands)** | 31% | **< 24%** | `RTO_CONFIRMED` / total NDRs |
| **Re-attempt / rescue success** | ~35% reached | **> 70%** | Rescued outcomes (`reattempt`, `address_update`, `prepaid`) / contacted |
| **Median time to resolve** | Next day (manual) | **< 2 hours** | `resolved_at - started_at` |
| **Cost per rescued shipment** | Manual calling | **< ₹10** | Measured LLM token cost / rescued count |
| **Compliance violations** | Unaudited | **0** | Masked PII, opt-out suppression, zero false promises |

## 5. Scope & Non-Scope

- **In scope (5-day build):** TMS client (30 rpm rate limiter, 429 `Retry-After`, 5xx backoff, pagination, `Idempotency-Key` + lost-response `GET` recovery), polling + webhook receiver, multilingual chat agent (`en`/`hinglish`/`hi`/`ta`) with confirm-before-write & IST 3-day/no-Sunday validation, pincode serviceability check, 1 reminder then ops handoff, PII masking, `STOP` opt-out, Ops Console with takeover & audited PII reveal, G1 eval harness, brand config, simulated/webhook voice escalation hook, exact `/api/eval/*` hooks.
- **Non-scope:** Live Meta WhatsApp BSP approval (web chat stands in), live payment checkout/refunds, live PSTN/Twilio dialing without webhook URL, active-active DB clustering.

## 6. Key Risks & Mitigations

| Risk | Mitigation |
| :--- | :--- |
| **Lost TMS write response → double booking** | Deterministic `Idempotency-Key`, pre-write PostgreSQL 16 ledger (`writes` table; SQLite fallback), `GET /v1/shipments/{awb}` reconciliation, background repair |
| **Dropped webhooks / flaky 30 rpm TMS** | Continuous polling as source of truth, client token bucket, 429/5xx retry with jitter |
| **False opt-out / abuse confusion** | Abuse check runs before STOP; STOP rejects `"near bus stop"` and `"stop wasting my time"` |
| **PII leakage to AI / logs** | `redact_for_llm()` strips phones, emails, pincodes, house numbers, and customer names before external LLM calls |
| **Unauthorized discounts / refunds** | Commitment replies come strictly from reviewed templates; monetary demands return `no_promise` |
| **Invalid date / pincode** | IST `today..today+3` (no Sundays) enforced in code; pincodes verified via `/v1/pincodes/{pin}` before confirming |

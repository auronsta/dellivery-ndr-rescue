# AI Walkthrough Prep — Dellivery NDR Rescue

## 12 Core Walkthrough Questions

1. **Why this architecture?**  
   Clean two-process separation: **Python/FastAPI + Uvicorn (`:8000`)** owns all backend APIs, AI orchestration (`backend/agent/`), TMS client (`backend/tms/`), PII boundary (`backend/mask.py`), background asyncio jobs (`backend/jobs.py`), and PostgreSQL 16 persistence via SQLAlchemy 2.0 + Alembic (`backend/db.py`, with SQLite rollback support), while **Next.js 16 (`:3000`)** strictly builds and serves the React ops UI (`src/app/console/`) and customer chat (`src/app/c/[id]/`), rewriting `/api/:path*` to FastAPI so browsers and evaluation callers share a single origin with zero Node.js backend logic.

2. **How does the agent understand customer intent?**  
   `extract_intent()` (`backend/agent/extract.py`) runs PII token redaction, then extracts structured JSON (`intent`, `date`, `day_offset`, `slot`, `address`, `reason`, `language`) via an OpenAI-compatible LLM (`backend/llm.py`) when configured, with a zero-cost deterministic multilingual fallback (`local_extraction()`).

3. **How does multilingual communication work?**  
   30.7% of NDRs in the pilot pack have `preferred_language: null`, so `detect_language()` (`backend/lang.py`) checks Unicode script ranges (Devanagari → `hi`, Tamil → `ta`) and Hinglish markers on every turn. Replies come from reviewed 4-language templates (`backend/agent/templates.py`) covering `en`, `hinglish`, `hi`, and `ta`.

4. **How are incorrect outcomes prevented?**  
   `decide()` (`backend/agent/policy.py`) never writes directly on the first turn for re-attempts, address updates, prepaid switches, or RTO. It validates date (`today..today+3` IST, no Sundays) and pincode (`GET /v1/pincodes/{pin}`), stores a `pending_json` proposal, asks the customer to confirm, and only executes the write after explicit confirmation.

5. **How does idempotency prevent duplicate reschedules?**  
   `Agent` acquires both an in-process `asyncio.Lock` and a persistent database `db_locks` lease (`agent:conv:{id}`), then `execute_write()` (`backend/tms/write_service.py`) computes `idem-{awb}-{action}-{sha256(payload)[:16]}` inside a transactional write (`PostgreSQL` row/table transaction or `SQLite` `BEGIN IMMEDIATE`) before sending. Completed keys return `deduped: True` immediately; retries reuse the exact same key.

6. **What happens when the TMS returns a 500 error?**  
   `TmsClient.request()` (`backend/tms/client.py`) retries 5xx, malformed JSON, and network errors up to 6 times with exponential backoff + jitter (`250ms` → `600ms` → `1.4s` → `3s` → `6s`), respecting the per-key 30 rpm `RateLimiter` (`backend/tms/rate_limit.py`) and honoring `Retry-After` on 429s.

7. **What happens when a write succeeds but its response is lost?**  
   After retries throw a `retryable` error, `execute_write()` calls `GET /v1/shipments/{awb}` and checks `matches_action(action, payload, snap)`. If the state is already applied, it marks the ledger `success` (`recovered: True`) with zero extra POSTs. Otherwise it marks `unknown` for background reconciliation (`retry_unknown_writes()`).

8. **How is PII protected?**  
   `redact_for_llm()` (`backend/mask.py`) strips phones (including `+91`, spaced, dashed), emails, pincodes, house/flat numbers, and known customer names before any external LLM prompt. Ops views return masked fields by default; raw PII requires `POST /api/conversations/{id}/reveal`, which fails closed (`401`) if `OPS_API_TOKEN` is unset and logs every authorized reveal to `pii_audit`. Customer chats require per-conversation HMAC capability tokens (`?t=`).

9. **How does human takeover work?**  
   `takeover()` sets `takeover_by` and `status='handoff'`. While set, `handle_customer_message()` queues incoming customer messages for ops and returns `[]` (zero bot replies, zero writes, zero reminders). Operators reply via `POST /api/conversations/{id}/messages` (`kind: 'ops'`) and resume via `release()`.

10. **How do we calculate rescue rate?**  
    `rescued / contacted` where `rescued` counts outcomes in `('reattempt', 'address_update', 'prepaid')` and `contacted` counts conversations with `messages_sent > 0`, computed directly from PostgreSQL (`compute_metrics()` in `backend/metrics.py`, excluding `AWB LIKE 'EVAL-%'` and `COALESCE(source, 'api') = 'eval'`).

11. **What would we measure in week 1 of a real rollout?**  
    First-contact latency (<30 min), reply rate by language & reason, pincode rejection rate, `unknown` write recovery rate, opt-out count & post-opt-out leakage (must be 0), takeover rate, wrong-reschedule escalations, median time to resolve (<2h), and measured ₹/rescued (<₹10).

12. **What would we improve with another two weeks?**  
    Add Redis/Celery worker queues for multi-replica horizontal scaling, wire Meta WhatsApp Business API + live Razorpay/payment link webhook confirmation, add real Twilio/Exotel voice fallback, add RBAC/SSO on `/console`, and expand the eval set with adversarial/noisy real transcripts.

---

## Role-Play Script: Explaining a Wrong Reschedule to Ritu (Ops Head)

**Ritu:** *"A customer in Pune complained our bot rescheduled their Wakefit order for Monday morning when they wanted Tuesday evening. Why did that happen?"*

**You (FDE):** *"Good catch — let's pull up the shipment in `/console/conversations/{id}`. Every action is logged end-to-end across three panels: the chat transcript, the `timeline`, and the `writes` ledger.*
1. *First, let's verify the raw customer message and what `extract_intent` detected (`date_rejected`, `action_proposed`, `action_confirmed`).*
2. *If the customer asked for Tuesday evening today (Friday), remember the TMS enforces a `today..today+3` window excluding Sunday — so our policy rejected Tuesday and proposed Monday, our nearest valid slot. If they replied 'Haan' thinking it meant Tuesday, that's a UX clarity issue in our date-rejection copy, not a rogue write.*
3. *On the TMS side, the `writes` ledger shows one `Idempotency-Key` and one attempt — so the courier wasn't double-booked.*
4. *Immediate fix: operator takes over, contacts the customer to correct or hold the slot, and we tighten the `date_invalid` template to make the substituted day unmistakable before rescheduling when the requested date changed."*

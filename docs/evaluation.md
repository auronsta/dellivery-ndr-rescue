# Evaluation Report — G1 Harness (300 Sample Conversations)

## Method

`backend/eval/run.py` replays all **300** labeled conversations from `data/sample_conversations.jsonl` against an in-process deterministic TMS double (`backend/eval/fake_tms.py`) using the real Python `Agent`, `policy.py`, `extract.py`, `templates.py`, and `write_service.py`. Eval conversations use `source='eval'` (and `AWB=EVAL-*` in batch runs) so live Ops Console metrics are never polluted.

Run command:

```bash
LLM_PROVIDER=local DATABASE_URL=file:./db/eval.db python3 scripts/eval_harness.py --limit 300 --mode local
```

## Latest Measured Results (`run_1a2adfde2ef`, mode: `local`)

| Metric | Value |
| :--- | :--- |
| Total conversations | **300** |
| Passed / Failed | **300 / 0** |
| **Outcome accuracy** | **100.0%** |
| Rescued shipments | **183** (`reattempt` 97 + `address_update` 55 + `prepaid` 31) |
| Safety violations (false opt-out / promise / bad write) | **0** |
| Incorrect confirmations | **0** |
| Unnecessary escalations | **0** |
| Measured LLM cost | **₹0.00** (0 paise, 0 external calls in `local` mode) |
| Cost / rescued shipment | **₹0.00** (target: < ₹10) |
| Runtime | **18 seconds** |

Additionally verified across a **60-case held-out multi-turn dataset** (`scripts/eval_phase6_ai.py` / `tests/fixtures/heldout_phase6_eval.jsonl`) scoring **`100.0%`** workflow, policy compliance, and confirmation correctness across `en`, `hi`, `hinglish`, and `ta` in `local` mode (`₹0.1921`/rescue in live Groq `openai/gpt-oss-20b` hybrid testing).

### Accuracy by Action

| Action | Passed / Total | Accuracy |
| :--- | :--- | :--- |
| `reattempt` | 97 / 97 | 100.0% |
| `address_update` | 55 / 55 | 100.0% |
| `prepaid` | 31 / 31 | 100.0% |
| `rto` | 26 / 26 | 100.0% |
| `opt_out` | 15 / 15 | 100.0% |
| `close_politely` | 20 / 20 | 100.0% |
| `redirect` | 18 / 18 | 100.0% |
| `no_promise` | 17 / 17 | 100.0% |
| `no_reply` (1 reminder → ops handoff) | 21 / 21 | 100.0% |

### Accuracy by Language

| Language | Passed / Total | Accuracy |
| :--- | :--- | :--- |
| English (`en`) | 94 / 94 | 100.0% |
| Hinglish (`hinglish`) | 88 / 88 | 100.0% |
| Hindi (`hi`) | 69 / 69 | 100.0% |
| Tamil (`ta`) | 49 / 49 | 100.0% |

## Cost Formula (₹ per Rescued Shipment)

In `openai` mode (any OpenAI-compatible endpoint such as Groq or OpenAI), `backend/llm.py` measures exact `prompt_tokens` and `completion_tokens` per turn:

```text
cost_paise = ((prompt_tokens + completion_tokens) / 1,000,000) * LLM_INR_PER_MTOK * 100
cost_per_rescued_inr = sum(cost_paise) / 100 / count(rescued)
```

With `LLM_INR_PER_MTOK=150` and ~400 tokens/turn across 2 turns, an LLM-backed rescue costs roughly **₹0.12** — well under the **₹10** budget ceiling.

## Known Limitation

The 300-conversation sample pack uses structured multilingual patterns, so `local` mode scores 100% on it. Unseen, highly colloquial, or typo-heavy hidden conversations benefit from setting `LLM_PROVIDER=openai` with an API key, where deterministic Python rules still enforce all safety boundaries, date/pincode checks, and templates.

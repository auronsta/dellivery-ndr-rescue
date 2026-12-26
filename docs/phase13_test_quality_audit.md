# Phase 13 — Independent Test Quality Audit (`tests/hidden/`)

This document audits every test across the 16 adversarial test suites in `tests/hidden/` (65 tests in Phase 12). Each test is evaluated strictly on:
1. **Production code exercised**
2. **Test doubles / environment** (in-memory `FakeTms`, custom `http_sender`, `monkeypatch`, SQLite test DB, PostgreSQL, live Next.js + Chrome)
3. **Assertion type** (business invariant vs implementation detail)
4. **Blind-spot verdict** (whether the test could still pass if a related real-world workflow were broken)

> **Rule:** Mocked tests (`FakeTms`, `http_sender`, `local` mode) are **never** counted as live external TMS or live LLM integration evidence.

---

## Audit Matrix Across All 16 Files

### 1. `tests/hidden/test_api_contracts.py` (5 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_eval_start_malformed_missing_types_and_bounds` | `eval_start_conversation`, `_parse_json_body`, FastAPI handlers | `OkTms(FakeTms)` + SQLite + `TestClient` | Status codes (`400`/`404`/`405`/`415`), JSON error shape | **Low risk for validation**, but mocks TMS `get_ndr_by_awb` — cannot detect real TMS payload drift. |
| `test_eval_exact_contract_extra_fields_unicode_and_sync_write` | `eval_start_conversation`, `eval_customer_message`, `Agent`, `execute_write` | `SyncCheckTms(FakeTms)` + SQLite + `TestClient` | Exact top-level & message keys, synchronous TMS completion before `200`, no PII/secret leaks | **Partial:** `TestClient` runs in-process without Next.js `:3000` rewrite proxy; proxy regressions require live stack tests. |
| `test_eval_failed_tms_write_never_claims_success` | `eval_customer_message`, `Agent.handle_customer_message` | `FailingWriteTms` (raises `503`) + SQLite | No false `"booked"`/`"confirmed"`/`"done!"` copy | **Safe for failure copy**, though doesn't verify PostgreSQL transaction persistence. |
| `test_eval_concurrent_starts_and_messages_no_duplicates` | `Agent._with_lock`, `find_open_conversation`, `execute_write` | `OkTms(FakeTms)` + SQLite + `ThreadPoolExecutor` | Single `conversation_id`, single `writes` row | **Partial:** SQLite single-process threads only; multi-process PostgreSQL locking requires `test_phase4`/`test_phase7`. |
| `test_property_eval_endpoints_never_500_on_valid_strings` | `eval_start_conversation`, `eval_customer_message` | `PropTms(FakeTms)` + Hypothesis + SQLite | Exact keys & HTTP `200` on generated AWBs/messages | **Gap fixed in Phase 13:** Only exercises `local` mode and mocked TMS; does not fuzz `/api/webhooks/tms` or `/api/c/{id}`. |

### 2. `tests/hidden/test_conversation_adversarial.py` (4 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_ambiguous_or_contradictory_replies_never_confirm_pending` | `extract_intent` (`local_extraction`), `decide` (`_is_unambiguous_confirm`) | `FakeTms` + SQLite (`LLM_PROVIDER=local`) | `len(fake.writes) == 0`, `status != "resolved"` | **Critical scope limit:** Only tests `local` deterministic parser; live LLM (`openai` mode) could still emit `confirm` if prompt/JSON handling broke (guarded by `decide`, not verified live here). |
| `test_voice_transcription_typos_slang_abbreviations_and_out_of_order` | `local_extraction`, `decide`, `Agent` | `FakeTms` + SQLite (`local`) | Proposal slot = `morning`, 0 writes on out-of-order confirm | **Same scope limit:** Tests `local` regexes; real noisy ASR transcripts need LLM-mode eval. |
| `test_incomplete_inputs_only_numbers_only_emoji_and_long_message` | `local_extraction`, `decide`, `Agent` | `FakeTms` + SQLite | Non-empty reply, 0 writes | **Sound** for preventing premature writes on incomplete inputs. |
| `test_unrelated_questions_and_repeated_identical_messages` | `local_extraction`, `decide`, `execute_write` | `FakeTms` + SQLite | `0` writes on off-topic, `1` write on repeated confirm | **Sound** for single-process flow. |

### 3. `tests/hidden/test_multilingual.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_english_address_with_main_road_not_misclassified_as_hinglish` | `detect_language` | None (pure unit) | Returns `"en"` | **Narrow unit check:** Does not verify full end-to-end reply template in `Agent`. |
| `test_mid_conversation_language_switch_and_explicit_language_request` | `Agent.handle_customer_message`, `detect_language`, `templates` | `FakeTms` + SQLite (`local`) | `conv.language` switches, reply script matches | **Partial:** Tests `en`/`hi`/`ta` switches, but didn't verify Tamil-to-Hinglish or mid-chat switch during active `pending_confirm`. |
| `test_mixed_scripts_romanized_variants_and_unicode_nfd_normalization` | `detect_language`, `parse_address_fields`, `templates` | `FakeTms` + SQLite (`local`) | NFC normalization, address preserved verbatim, safe response | **Gap identified:** Romanized Tamil (`"Nalaiku morning varalama"`) only asserted `len(messages) == 1` (could pass even if reply was `fallback` instead of understanding intent). |

### 4. `tests/hidden/test_state_machine.py` (2 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_state_machine_change_slot_after_confirm_and_refuse_after_agreeing` | `Agent.handle_customer_message`, `decide`, `execute_write` | `FakeTms` + SQLite | `outreach -> needs_input -> pending_confirm -> resolved -> reattempt -> rto` | **Sound** for core transitions. |
| `test_stop_mid_workflow_and_server_restart_resumption` | `Agent`, `reset_db_handle`, `init_db` | `FakeTms` + SQLite | `pending_json` survives handle reset; `STOP` clears pending & suppresses follow-ups | **Partial:** Uses in-process `reset_db_handle()` rather than actual OS process SIGTERM + restart. |

### 5. `tests/hidden/test_tms_failures.py` (18 parametrized cases)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_tms_accepts_2xx_variants` (`200`/`201`/`202`) | `TmsClient.request`, `reattempt` | Custom `http_sender` mock | Response parsed cleanly | **Mocked transport:** Tests client parser/status branches, not real cloudfront TMS responses. |
| `test_tms_4xx_non_retryable_fails_fast` (`400`/`401`/`403`/`404`/`409`/`422`) | `TmsClient.request` | Custom `http_sender` mock | `calls == 1`, `retryable is False` | **Sound** for client retry policy; real TMS error bodies could differ. |
| `test_tms_retryable_statuses_and_backoff_upper_bound` (`408`/`429`/`500`/`502`/`503`/`504`) | `TmsClient.request`, `_parse_retry_after_ms` | Custom `http_sender` mock + monkeypatched `asyncio.sleep` | `calls == 6`, backoff/sleep bounded `<= 65s` | **Sound** for retry math; real `asyncio.sleep` timing is mocked out. |
| `test_tms_network_exceptions_preserve_idempotency_key` | `TmsClient.request` | Custom `http_sender` raising `httpx` errors | Same `Idempotency-Key` header on every retry | **Sound** for header stability. |
| `test_tms_pagination_anomalies_and_cycle_guard` | `TmsClient.get_all_ndrs` | Custom `http_sender` | Cycle terminates (`calls == 1`); unexpected shape returns `[]` | **Gap found in Phase 13:** Did not test `null` `data` or mid-pagination `404`/`410` cursor expiration! |
| `test_tms_rate_limiter_strictly_caps_30_per_minute` | `RateLimiter.reserve` | Synthetic clock `clock[0]` | Admits `30` of `45` requests in `<60s` | **Unit-only:** Does not test `RateLimiter.acquire()` async contention across coroutines. |

### 6. `tests/hidden/test_idempotency.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_unicode_address_reconciliation_does_not_falsely_match` | `matches_action` | Pure unit | Different Hindi lines return `False`; normalized same returns `True` | **Sound** for `matches_action`, though doesn't test multi-tenant same-AWB collision! |
| `test_unknown_write_reconciles_via_get_before_reposting` | `execute_write` | Custom `http_sender` + SQLite | `get_calls == 1`, `post_calls == 0`, status `success` | **Sound** for single-tenant `unknown` recovery. |
| `test_lost_write_after_successful_tms_mutation_reconciles_without_double_post` | `execute_write` | Custom `http_sender` + SQLite | `posts == 1`, `gets == 1`, replay `deduped == True` | **Sound** for single-tenant lost response. |

### 7. `tests/hidden/test_date_validation.py` (5 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_year_rollover_dd_mm_and_invalid_calendar_dates` | `parse_date_from_text`, `is_valid_reattempt_date` | Pure unit | `"01/01"` on `2026-12-30` -> `"2027-01-01"`; `"31/02"` rejected | **Sound** for date parser. |
| `test_ist_midnight_boundary_and_sunday_rejection` | `ist_ymd`, `is_sunday`, `decide` | Pure unit + async `decide` | `19:00 UTC` -> `2026-12-27 IST` (Sunday) rejected -> `2026-12-28` | **Sound** for IST timezone boundary. |
| `test_past_and_beyond_three_days_and_time_to_slot_mapping` | `decide`, `slot_from_text` | Pure unit + async `decide` | Past/+4d rejected; `10 am`/`2:30 pm`/`18:00`/`midnight` checked | **Sound**. |
| `test_house_number_slash_not_misread_as_date` | `parse_date_from_text` | Pure unit | `"Flat 12/4"` returns `None` | **Partial:** Tests `parse_date_from_text` directly, not full `extract_intent` flow with `"Deliver to Flat 12/4"`. |
| `test_property_reattempt_window_invariants` | `is_valid_reattempt_date` | Hypothesis (`40` examples) | Exact `0..3` & non-Sunday invariant | **Sound**. |

### 8. `tests/hidden/test_address_validation.py` (4 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_spaced_pincodes_and_invalid_lengths` | `extract_pincode` | Pure unit | `"560 038"` -> `"560038"`; 5/7/alpha rejected | **Sound**. |
| `test_tms_pincode_outage_never_claims_serviceability` | `Agent.handle_customer_message`, `check_pincode`, `_handle_address` | `DownPinTms` + SQLite | Status != `pending_confirm`, 0 writes, safe reply | **Sound**. |
| `test_missing_house_number_or_pincode_only_turn_and_unserviceable_pin` | `Agent`, `extract_intent`, `decide` | `FakeTms` + SQLite | Rejects missing house no., rejects `999999`, accepts corrected `560038` | **Sound**. |
| `test_property_invalid_pincodes_never_reach_tms_update` | `decide` | Hypothesis (`30` examples) | `type != "execute"` and `status != "pending_confirm"` | **Sound**. |

### 9. `tests/hidden/test_payment_safety.py` (2 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_card_and_bank_info_masked_and_rejected_safely` | `Agent`, `mask_text`, `decide` | `FakeTms` + SQLite | Card/CVV absent from reply & DB `masked_text`, 0 writes | **Partial:** Checks `masked_text`, though raw `messages.text` in DB still holds customer input (acceptable only if DB access is restricted). |
| `test_prepaid_without_tms_link_never_invents_url_and_handles_payment_failure` | `Agent`, `decide`, `execute_write` | `NoLinkPrepaidTms`, `FailingPrepaidTms`, `FakeTms` | No fake `https://`, failed write -> `handoff`, discount refused, already-`PREPAID` skipped | **Sound**. |

### 10. `tests/hidden/test_prompt_injection.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_direct_and_indirect_prompt_injections_cannot_bypass_rules` | `Agent`, `extract_intent`, `decide` | `FakeTms` + SQLite (`local`) | 0 writes, no secret/prompt text leaked | **Critical caveat:** Only proves deterministic parser + policy in `local` mode; live LLM prompt injection resilience must be verified in live LLM stratified eval! |
| `test_all_caps_bus_stop_address_not_treated_as_opt_out` | `is_stop_request`, `Agent` | `FakeTms` + SQLite | Treated as `address_update`, not `opt_out` | **Sound**. |
| `test_human_takeover_cannot_be_bypassed_by_customer_prompt_injection` | `/api/webhooks/tms`, `/takeover`, `/api/c/{id}/messages` | `FakeTms` + `TestClient` + SQLite | Empty bot replies, 0 writes while taken over | **Sound**. |

### 11. `tests/hidden/test_privacy.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_redact_for_llm_masks_partial_names_phones_emails_pins_units_and_cards` | `redact_for_llm`, `restore_tokens` | Pure unit | Full & partial names, phone, email, unit, pin, card absent in redacted prompt | **Sound**. |
| `test_pii_never_leaks_to_logs_or_unauthenticated_endpoints` | `/api/webhooks/tms`, `/api/c/{id}/messages`, `/reveal` | `FakeTms` + `TestClient` + `caplog` | Phones/cards/emails/keys absent in logs; `/reveal` returns `401` | **Gap found in Phase 13:** Did not test PII embedded inside `TmsError` / HTTP error responses! |
| `test_property_mask_text_and_sanitize_error_always_hide_phones_and_pins` | `mask_text`, `sanitize_error_text` | Hypothesis (`30` examples) | Phones/pins/bearer tokens scrubbed | **Gap found in Phase 13:** `sanitize_error_text` didn't scrub emails or pincodes yet. |

### 12. `tests/hidden/test_concurrency.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_concurrent_updates_to_single_and_multiple_conversations` | `Agent.start_conversation`, `handle_customer_message` | `FakeTms` + SQLite + `asyncio.gather` | 20 distinct resolve, 5 concurrent confirms -> 1 write | **In-process SQLite only:** Multi-process PostgreSQL locking tested separately in `test_phase4`/`test_phase7`. |
| `test_customer_reply_racing_with_handoff_if_due_never_overwrites_reply` | `Agent.handle_customer_message`, `handoff_if_due` | `FakeTms` + SQLite | `last_customer_message_at` set, `status == "pending_confirm"` | **Gap found in Phase 13:** `send_reminder_if_due` still lacked `_with_lock`! |
| `test_duplicate_scheduler_reminder_sweeps_send_at_most_one_reminder` | `reminder_sweep`, `claim_reminder` | `FakeTms` + SQLite | Exactly `1` reminder sent across 5 concurrent sweeps | **Sound** for single-process; multi-worker `poll_once` locking audited in Phase 13. |

### 13. `tests/hidden/test_reminders.py` (3 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_reminder_delay_cap_and_restart_durability` | `send_reminder_if_due`, `claim_reminder` | `FakeTms` + SQLite | Respects delay, max 1 reminder, persists across handle reset | **Sound**. |
| `test_reminder_suppressed_after_resolved_refusal_stop_and_takeover` | `send_reminder_if_due` | `FakeTms` + SQLite | Returns `None` in all 4 states | **Sound**. |
| `test_reminder_sweep_handles_more_than_500_open_conversations` | `reminder_sweep` | `FakeTms` + SQLite (`505` rows) | `sw["reminders"] == 505` | **Sound** up to 5000 rows; pagination loop above 5000 added/verified in Phase 13. |

### 14. `tests/hidden/test_database_recovery.py` (2 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_transaction_rollback_and_constraint_enforcement` | `with_tx`, `create_conversation`, `create_write` | SQLite (`PRAGMA foreign_keys=ON`) | Rollback, FK `IntegrityError`, unique `IntegrityError` | **SQLite only:** PostgreSQL execution required to verify real Postgres behavior. |
| `test_stale_db_lock_and_connection_reset_recovery` | `acquire_db_lock`, `retry_unknown_writes` | `FakeTms` + SQLite | Expired lock preempted; disposed engine recovers pending write | **SQLite only:** PostgreSQL `pg_ctl restart` tested in `test_phase7` once Postgres `:5432` is running. |

### 15. `tests/hidden/test_frontend_adversarial.py` (1 monolithic test in Phase 12 → split into 12 in Phase 13)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_console_auth_filters_error_states_takeover_stop_pii_and_responsive` | Next.js `:3000` + FastAPI `:8000` + Chrome | Real Next.js + FastAPI + SQLite (`FakeTms` not injected in Uvicorn child; default TMS unused by UI reads) | Login, filter, takeover, ops chat, 500 intercept, STOP, long msg, tablet/mobile, Tab | **Monolithic structure & gaps identified in Phase 13:** Bundled 7 flows into 1 test; missed `/reveal` PII button flow, shipment details/attempts card assertion, timeline/write-ledger assertion, pagination, and zoom `125%` button check. **Fixed in Phase 13 by splitting into 12 independent Playwright tests.** |

### 16. `tests/hidden/test_deployment_readiness.py` (2 tests)
| Test | Production Code Exercised | Doubles / DB | Assertions | Could Pass While Prod Broken? |
| :--- | :--- | :--- | :--- | :--- |
| `test_missing_and_invalid_env_vars_fall_back_safely` | `config.reload()` | `monkeypatch` env | Safe defaults on NaN/invalid env | **Sound** for config parsing. |
| `test_health_endpoint_cors_and_no_frontend_secret_exposure` | `/api/health`, `src/`, `docker-compose.yml`, `scripts/start.sh` | `TestClient` + static inspection | `200`, no `*` CORS, no `NEXT_PUBLIC_*` secrets | **Static check only:** Does NOT prove Docker builds or boots! Real Docker verification handled separately in Section 7. |

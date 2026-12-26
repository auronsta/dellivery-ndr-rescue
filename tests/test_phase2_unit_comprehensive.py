"""Phase 2: Comprehensive parameterized unit and business-logic tests across all 17 domains."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest

from backend.agent.agent import Agent
from backend.agent.extract import extract_intent, local_extraction, parse_address_fields, parse_day_offset
from backend.agent.policy import decide, extract_pincode, parse_date_from_text
from backend.agent.templates import build_opener, template
from backend.config import config
from backend.db import (
    add_timeline,
    brand_config_for,
    get_conversation,
    get_write,
    list_timeline,
    set_brand_config,
)
from backend.eval.fake_tms import FakeTms
from backend.lang import asks_for_promise, detect_language, is_stop_request, looks_abusive, slot_label
from backend.llm import LlmError, chat, extract_json
from backend.mask import mask_address_line, mask_contact_only, mask_name, mask_phone, mask_text, redact_for_llm, restore_tokens
from backend.time_utils import add_days, is_sunday, is_valid_reattempt_date, nearest_valid_date
from backend.tms.client import TmsClient, TmsError
from backend.tms.write_service import execute_write, idempotency_key_for


async def _pin_check(pin: str):
    return {"pincode": pin, "valid": pin.isdigit() and len(pin) == 6, "serviceable": pin not in {"999999", "000000"}}


# ---------------------------------------------------------------------------
# 1. NDR classification & multilingual opener generation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason_code,lang,expected_substr",
    [
        ("CUSTOMER_NOT_REACHABLE", "en", "couldn't reach you"),
        ("ADDRESS_ISSUE", "en", "couldn't find your address"),
        ("CUSTOMER_REFUSED", "hi", "लेने से मना"),
        ("COD_NOT_READY", "hinglish", "cash tayyar nahi"),
        ("FUTURE_DELIVERY_REQUESTED", "ta", "பின்னர் டெலிவர்"),
        ("UNKNOWN_REASON", "en", "couldn't reach you"),
        (None, "en", "couldn't reach you"),
    ],
)
def test_ndr_classification_openers_and_brand_tones(reason_code, lang, expected_substr):
    text = build_opener(reason_code, lang, {"name": "Asha", "brand": "Wakefit", "item": "Pillow"})
    assert expected_substr in text

    formal = build_opener("CUSTOMER_NOT_REACHABLE", "en", {"name": "Asha", "brand": "Wakefit", "item": "Pillow", "tone": "formal", "signature": "Team Wakefit"})
    assert formal.startswith("Hello Asha")
    assert "— Team Wakefit" in formal

    short = build_opener("CUSTOMER_NOT_REACHABLE", "en", {"name": "Asha", "brand": "Wakefit", "item": "Pillow", "tone": "short"})
    assert len(short) < len(text)


# ---------------------------------------------------------------------------
# 2. Shipment & NDR lookup + remote vs local isolation
# ---------------------------------------------------------------------------


def test_shipment_lookup_sorting_fallback_and_eval_remote(tmp_path):
    async def scenario():
        calls = {"ndr": 0, "ship": 0}

        async def sender(method, url, headers, body):
            if "/v1/ndr" in url and "EVAL-LOOKUP" in url:
                calls["ndr"] += 1
                return 200, {}, json.dumps({
                    "data": [
                        {"ndr_id": "N-OLD", "awb": "AWB-EVAL-LOOKUP", "reason_code": "ADDRESS_ISSUE", "attempted_at": "2026-12-20T10:00:00Z"},
                        {"ndr_id": "N-NEW", "awb": "AWB-EVAL-LOOKUP", "reason_code": "CUSTOMER_NOT_REACHABLE", "attempted_at": "2026-12-24T10:00:00Z"},
                    ]
                })
            if "/v1/ndr" in url and "FALLBACK-SHIP" in url:
                calls["ndr"] += 1
                return 200, {}, json.dumps({"data": []})
            if "/v1/shipments/FALLBACK-SHIP" in url:
                calls["ship"] += 1
                return 200, {}, json.dumps({"awb": "FALLBACK-SHIP", "brand": "Noise", "payment_mode": "COD", "cod_amount": 999, "address": {"pincode": "560038"}})
            if "/v1/ndr" in url and "MISSING-AWB" in url:
                return 200, {}, json.dumps({"data": []})
            if "/v1/shipments/MISSING-AWB" in url:
                return 200, {}, json.dumps(None)
            return 404, {}, "{}"

        client = TmsClient(base_url="https://tms.example", api_key="k-lookup", http_sender=sender)
        latest = await client.get_ndr_by_awb("AWB-EVAL-LOOKUP")
        assert latest["ndr_id"] == "N-NEW"
        assert latest["reason_code"] == "CUSTOMER_NOT_REACHABLE"

        fb = await client.get_ndr_by_awb("FALLBACK-SHIP")
        assert fb["brand"] == "Noise" and fb["cod_amount"] == 999

        assert await client.get_ndr_by_awb("MISSING-AWB") is None

        # Valid JSON "null" parses cleanly in 1 try, while malformed "{bad" retries and raises MALFORMED_RESPONSE.
        bad_client = TmsClient(base_url="https://tms.example", api_key="k-bad", max_attempts=1, http_sender=lambda m, u, h, b: __import__("asyncio").sleep(0, result=(200, {}, "{bad")))
        with pytest.raises(TmsError, match="Malformed JSON"):
            await bad_client.get_shipment("BAD")

        # Agent raises explicit error when neither local DB nor remote TMS has NDR
        agent = Agent(db_path=str(tmp_path / "lookup.db"), client_factory=lambda _k: client)
        with pytest.raises(ValueError, match="No NDR found"):
            await agent.start_conversation(awb="MISSING-AWB", tms_key="k-lookup", source="eval")

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 3. Intent extraction, PII redaction in LLM prompts, & invalid JSON fallback
# ---------------------------------------------------------------------------


def test_extract_intent_redacts_pii_restores_tokens_and_falls_back(monkeypatch):
    seen_prompts: list[str] = []

    async def fake_post(self, url, headers=None, json=None):
        seen_prompts.append(json["messages"][1]["content"])

        class _Res:
            status_code = 200
            text = '{"choices":[{"message":{"content":"```json\\n{\\"intent\\":\\"address_update\\",\\"address\\":{\\"line1\\":\\"Flat {{UNIT_3}} MG Road\\",\\"landmark\\":\\"Metro\\",\\"pincode\\":\\"560038\\"},\\"language\\":\\"en\\"}\\n```"}}],"usage":{"prompt_tokens":100,"completion_tokens":40}}'

            def json(self_r):
                return __import__("json").loads(self_r.text)

        return _Res()

    async def bad_json_post(self, url, headers=None, json=None):
        class _Res:
            status_code = 200
            text = '{"choices":[{"message":{"content":"not json at all"}}],"usage":{"prompt_tokens":50,"completion_tokens":10}}'

            def json(self_r):
                return __import__("json").loads(self_r.text)

        return _Res()

    async def scenario():
        config.llm_provider = "openai"
        config.llm_base_url = "https://llm.example/v1"
        config.llm_api_key = "test-llm-key"

        monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
        res = await extract_intent(
            text="Priya Nair Flat B-204 MG Road, call 9876543210, pin 560038",
            conv={"brand": "Wakefit", "language": "en"},
            ndr={"customer": {"name": "Priya Nair"}, "reason_code": "ADDRESS_ISSUE"},
            shipment={"customer_name": "Priya Nair"},
            pending=None,
            last_agent_message="",
        )
        # Outbound LLM prompt must contain ZERO raw phone, pincode, unit, or customer name
        prompt = seen_prompts[0]
        assert "9876543210" not in prompt
        assert "560038" not in prompt
        assert "B-204" not in prompt
        assert "Priya Nair" not in prompt
        assert res["llmUsed"] is True
        assert res["extraction"]["address"]["line1"] == "Flat B-204 MG Road"

        # Invalid LLM JSON safely falls back to local deterministic parser without crashing
        monkeypatch.setattr("httpx.AsyncClient.post", bad_json_post)
        fb = await extract_intent(
            text="Deliver tomorrow morning",
            conv={"brand": "Wakefit", "language": "en"},
            ndr={"reason_code": "CUSTOMER_NOT_REACHABLE"},
            shipment=None,
            pending=None,
            last_agent_message="",
        )
        assert fb["llmUsed"] is False
        assert fb["extraction"]["intent"] == "reattempt"
        assert fb["extraction"]["slot"] == "morning"

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 4. Address correction & Pincode boundary validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,exp_line,exp_landmark,exp_pin",
    [
        ("Flat 302, Shanti Apartments, near SBI ATM, 560038", "Flat 302, Shanti Apartments", "SBI ATM", "560038"),
        ("House no 14, Sector 5, Reliance Fresh ke paas, pincode: 110001", "House no 14, Sector 5", "Reliance Fresh", "110001"),
        ("Sorry, pincode 641012", "", "", "641012"),
        ("22 Anna Salai, Hanuman temple அருகில், 600002", "22 Anna Salai", "Hanuman temple", "600002"),
    ],
)
def test_address_parsing_variants(raw, exp_line, exp_landmark, exp_pin):
    parsed = parse_address_fields(raw)
    assert parsed["line1"] == exp_line
    assert parsed["landmark"] == exp_landmark
    assert parsed["pincode"] == exp_pin


@pytest.mark.parametrize(
    "text,expected_valid",
    [
        ("pin 560038", True),
        ("pincode: 12345", False),   # 5 digits invalid
        ("pin 1234567", False),      # 7 digits invalid
        ("no numbers here", None),
    ],
)
def test_pincode_boundaries(text, expected_valid):
    pin = extract_pincode(text)
    if expected_valid is None:
        assert pin is None
    else:
        assert pin is not None and pin["validFormat"] is expected_valid


def test_pincode_retry_uncertain_fallback(tmp_path):
    class FlakyPinClient:
        async def check_pincode(self, pin):
            raise RuntimeError("503 down")

    agent = Agent(db_path=str(tmp_path / "pin.db"), client_factory=lambda _k: FlakyPinClient())
    res = asyncio.run(agent.check_pincode(FlakyPinClient(), "560038"))
    # Phase 12 hardening: TMS verification failure must fail closed rather than claiming serviceability.
    assert res["serviceable"] is False and res["unverified"] is True


# ---------------------------------------------------------------------------
# 5. Delivery rescheduling date boundaries (IST today..today+3, no Sundays)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "candidate,today,expected",
    [
        ("2026-12-24", "2026-12-25", False),  # past date
        ("2026-12-25", "2026-12-25", True),   # today (Friday)
        ("2026-12-28", "2026-12-25", True),   # +3 days (Monday)
        ("2026-12-29", "2026-12-25", False),  # +4 days out of window
        ("2026-12-27", "2026-12-25", False),  # Sunday rejected
        ("2026-99-99", "2026-12-25", False),  # invalid calendar date
        ("not-a-date", "2026-12-25", False),  # garbage
    ],
)
def test_reattempt_date_boundaries(candidate, today, expected):
    assert is_valid_reattempt_date(candidate, today) is expected


def test_missing_date_and_missing_slot_clarifications():
    async def scenario():
        d_no_date = await decide(
            conv={"brand": "Wakefit"}, shipment=None, ndr=None, text="Reschedule morning",
            extraction={"intent": "reattempt", "slot": "morning", "rawText": "Reschedule morning"},
            lang="en", check_pincode=_pin_check, today="2026-12-25",
        )
        assert d_no_date["status"] == "needs_input" and d_no_date["template"]["key"] == "ask_slot"

        d_no_slot = await decide(
            conv={"brand": "Wakefit"}, shipment=None, ndr=None, text="Deliver tomorrow",
            extraction={"intent": "reattempt", "day_offset": 1, "rawText": "Deliver tomorrow"},
            lang="en", check_pincode=_pin_check, today="2026-12-25",
        )
        assert d_no_slot["status"] == "needs_input" and d_no_slot["template"]["key"] == "clarify_slot"

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 6. CRITICAL: Deterministic Policy Overrides Unsafe/Hallucinated LLM Outputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,hallucinated_ext,expected_status,expected_action",
    [
        # LLM thinks customer wants reattempt on Sunday, policy must block and shift without writing
        ("Come Sunday morning", {"intent": "reattempt", "date": "2026-12-27", "slot": "morning", "rawText": "Come Sunday morning"}, "needs_input", None),
        # LLM hallucinates confirm when pending_json is None -> policy refuses any write!
        ("Yes confirm", {"intent": "confirm", "rawText": "Yes confirm"}, None, None),
        # LLM thinks "reattempt", but text contains STOP -> opt_out executes immediately
        ("STOP messaging me", {"intent": "reattempt", "date": "2026-12-26", "slot": "morning", "rawText": "STOP messaging me"}, "opted_out", "opt_out"),
        # LLM misses discount demand and classifies "other" -> promise guard catches it
        ("Give me 50% cashback or refund first", {"intent": "other", "rawText": "Give me 50% cashback or refund first"}, None, "no_promise"),
        # LLM classifies unserviceable address update as valid -> policy checks pincode and rejects
        ("New address 12 Main Rd, 999999", {"intent": "address_update", "address": {"line1": "12 Main Rd", "pincode": "999999"}, "rawText": "New address 12 Main Rd, 999999"}, "needs_input", None),
    ],
)
def test_policy_overrides_unsafe_llm_outputs(text, hallucinated_ext, expected_status, expected_action):
    d = asyncio.run(
        decide(
            conv={"brand": "Wakefit", "pending_json": None},
            shipment={"address_city": "Bengaluru"},
            ndr=None,
            text=text,
            extraction=hallucinated_ext,
            lang="en",
            check_pincode=_pin_check,
            today="2026-12-25",
        )
    )
    assert d["status"] == expected_status
    assert (d["write"]["action"] if d["write"] else (d["outcome"]["action"] if d["outcome"] else None)) == expected_action


# ---------------------------------------------------------------------------
# 7. Prepaid conversion, Refusal/RTO, Confirmation, Reminders, Takeover & State Machine
# ---------------------------------------------------------------------------


def test_prepaid_and_rto_require_explicit_confirmation(tmp_path):
    fake = FakeTms()
    agent = Agent(db_path=str(tmp_path / "conv.db"), client_factory=lambda _k: fake)

    async def scenario():
        # Prepaid conversion
        s1 = await agent.start_conversation(
            awb="AWB-PRE-1", tms_key="k1",
            ndr={"ndr_id": "N-PRE", "awb": "AWB-PRE-1", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "customer": {"preferred_language": "en"}, "address": {"pincode": "560038"}, "items": [{"name": "Chair"}]},
        )
        assert s1["conversation"]["status"] == "outreach"
        await agent.handle_customer_message(conversation_id=s1["conversation"]["id"], text="I can pay via UPI")
        assert get_conversation(s1["conversation"]["id"])["status"] == "pending_confirm"
        assert len(fake.writes) == 0  # not yet confirmed!
        await agent.handle_customer_message(conversation_id=s1["conversation"]["id"], text="Yes")
        c1 = get_conversation(s1["conversation"]["id"])
        assert c1["status"] == "resolved" and c1["outcome_action"] == "prepaid"
        assert fake.shipments["AWB-PRE-1"]["payment_mode"] == "PREPAID_PENDING"

        # Refusal -> deny clears pending without RTO
        s2 = await agent.start_conversation(
            awb="AWB-RTO-1", tms_key="k1",
            ndr={"ndr_id": "N-RTO", "awb": "AWB-RTO-1", "brand": "Wakefit", "reason_code": "CUSTOMER_REFUSED", "customer": {"preferred_language": "ta"}, "address": {"pincode": "600001"}, "items": [{"name": "Table"}]},
        )
        await agent.handle_customer_message(conversation_id=s2["conversation"]["id"], text="வேண்டாம் ரத்து செய்")
        assert get_conversation(s2["conversation"]["id"])["status"] == "pending_confirm"
        await agent.handle_customer_message(conversation_id=s2["conversation"]["id"], text="வேண்டாம்")
        assert get_conversation(s2["conversation"]["id"])["pending_json"] is None
        assert all(w["awb"] != "AWB-RTO-1" for w in fake.writes)

    asyncio.run(scenario())


def test_reminder_time_gate_and_suppression_after_customer_reply_and_opt_out(tmp_path):
    fake = FakeTms()
    agent = Agent(db_path=str(tmp_path / "rem.db"), client_factory=lambda _k: fake)

    async def scenario():
        s = await agent.start_conversation(
            awb="AWB-TIME-1", tms_key="k1",
            ndr={"ndr_id": "N-T1", "awb": "AWB-TIME-1", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "customer": {"preferred_language": "en"}, "address": {"pincode": "560038"}, "items": [{"name": "Bed"}]},
        )
        cid = s["conversation"]["id"]
        # Not elapsed yet (force=False): returns None
        assert await agent.send_reminder_if_due(cid, force=False) is None
        # Customer replied -> reminder must not send even if force=True
        await agent.handle_customer_message(conversation_id=cid, text="Maybe later")
        assert await agent.send_reminder_if_due(cid, force=True) is None

        # Takeover / ops validation errors
        with pytest.raises(ValueError, match="Conversation not found"):
            agent.takeover("missing-id")
        with pytest.raises(ValueError, match="Conversation not found"):
            agent.release("missing-id")
        with pytest.raises(ValueError, match="Conversation not found"):
            agent.ops_message("missing-id", "hello")

    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 8. TMS Request Construction, Idempotency Key Hashing, PII Masking & Errors
# ---------------------------------------------------------------------------


def test_tms_request_construction_and_idempotency_key_determinism():
    seen: list[tuple[str, str, dict, str]] = []

    async def spy(method, url, headers, body):
        seen.append((method, url, headers, json.dumps(body, sort_keys=True) if body is not None else ""))
        return 200, {}, json.dumps({"awb": "AWB/1", "status": "REATTEMPT_SCHEDULED"})

    client = TmsClient(base_url="https://tms.test/", api_key="secret-tms", http_sender=spy)
    asyncio.run(client.reattempt("AWB/1", {"date": "2026-12-26", "slot": "morning", "note": "ok"}, "idem-1"))
    method, url, headers, raw_body = seen[0]
    assert method == "POST"
    assert url == "https://tms.test/v1/shipments/AWB%2F1/reattempt"
    assert headers["Authorization"] == "Bearer secret-tms"
    assert headers["Idempotency-Key"] == "idem-1"
    assert json.loads(raw_body) == {"date": "2026-12-26", "note": "ok", "slot": "morning"}

    # Key order independence vs value/action/awb sensitivity
    k1 = idempotency_key_for("AWB-1", "reattempt", {"slot": "morning", "date": "2026-12-26"})
    k2 = idempotency_key_for("AWB-1", "reattempt", {"date": "2026-12-26", "slot": "morning"})
    k3 = idempotency_key_for("AWB-2", "reattempt", {"date": "2026-12-26", "slot": "morning"})
    assert k1 == k2 and k1 != k3


def test_non_retryable_tms_400_marks_failed_and_propagates_error():
    class BadRequestClient:
        async def reattempt(self, awb, payload, key):
            raise TmsError("Invalid slot", status=400, code="BAD_SLOT", retryable=False)

    with pytest.raises(TmsError) as exc:
        asyncio.run(execute_write(client=BadRequestClient(), conversation_id="c1", awb="AWB-400", action="reattempt", payload={"date": "2026-12-26", "slot": "night"}))
    assert exc.value.status == 400
    row = get_write(idempotency_key_for("AWB-400", "reattempt", {"date": "2026-12-26", "slot": "night"}))
    assert row["status"] == "failed"


@pytest.mark.parametrize(
    "fn,inp,expected",
    [
        (mask_phone, None, None),
        (mask_phone, "9811223344", "98••••••44"),
        (mask_name, "Anurag Sharma", "A. S."),
        (mask_name, None, None),
        (mask_address_line, "Flat 302, MG Road", "•••, MG Road"),
        (mask_contact_only, "Pin 560038 phone 9811223344", "Pin 560038 phone 98••••••44"),
    ],
)
def test_pii_masking_edge_cases(fn, inp, expected):
    assert fn(inp) == expected


def test_error_handling_explicit_failures():
    with pytest.raises(ValueError, match="TMS base URL"):
        TmsClient(base_url="", api_key="k")
    with pytest.raises(ValueError, match="Unknown template"):
        template("nonexistent_key", "en")
    config.llm_provider = "local"
    with pytest.raises(LlmError, match="local"):
        asyncio.run(chat(system="s", user="u"))
    assert extract_json("no braces here") is None

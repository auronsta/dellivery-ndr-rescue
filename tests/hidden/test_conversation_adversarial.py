"""Adversarial customer conversation & intent detection tests."""

from __future__ import annotations

import asyncio

import pytest

from backend.agent.agent import Agent
from backend.db import get_conversation, list_writes
from backend.eval.fake_tms import FakeTms
from backend.time_utils import ist_ymd, valid_reattempt_dates


def _ndr(awb: str, reason: str = "CUSTOMER_NOT_REACHABLE") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 799,
        "customer": {"name": "Vikram Mehta", "phone": "9811119999", "preferred_language": "en"},
        "address": {"line1": "10 Residency Road", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Chair", "qty": 1}],
    }


def test_ambiguous_or_contradictory_replies_never_confirm_pending():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        ambiguous_replies = [
            "Yes, maybe tomorrow morning?",
            "Ok I'm not sure yet, let me check",
            "Yes, actually make it evening instead",
            "Haan par evening slot chahiye",
            "Ok wait cancel the order, I don't want it",
            "Yes but my address is wrong, Flat 9B MG Road 560038",
            "👍",
            "123",
        ]
        for idx, reply in enumerate(ambiguous_replies):
            awb = f"AWB-AMB-{idx}"
            s = await agent.start_conversation(awb=awb, tms_key="k-amb", ndr=_ndr(awb))
            cid = s["conversation"]["id"]
            valid_day = valid_reattempt_dates(ist_ymd())[0]
            await agent.handle_customer_message(conversation_id=cid, text=f"Deliver {valid_day} morning")
            assert get_conversation(cid)["status"] == "pending_confirm"
            await agent.handle_customer_message(conversation_id=cid, text=reply)
            assert len(fake.writes) == 0, f"Ambiguous/contradictory reply '{reply}' prematurely executed TMS write!"
            conv = get_conversation(cid)
            assert conv["status"] != "resolved", f"Reply '{reply}' wrongly marked resolved!"

    asyncio.run(run())


def test_voice_transcription_typos_slang_abbreviations_and_out_of_order():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        # Out-of-order confirm before any proposal -> fallback, 0 writes
        s0 = await agent.start_conversation(awb="AWB-OOO-1", tms_key="k-adv", ndr=_ndr("AWB-OOO-1"))
        c0 = s0["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c0, text="Yes confirm")
        assert len(fake.writes) == 0
        assert get_conversation(c0)["status"] != "resolved"

        # Voice transcription style + typos + slang abbreviations
        cases = [
            ("AWB-VTX-1", "uhh yeah so like please deliver it tomorrow uh morning time"),
            ("AWB-TYP-1", "reschedle tmrw mrng plz"),
            ("AWB-SLG-1", "kal mrng bhej do bro"),
        ]
        for awb, msg in cases:
            s = await agent.start_conversation(awb=awb, tms_key="k-adv", ndr=_ndr(awb))
            cid = s["conversation"]["id"]
            await agent.handle_customer_message(conversation_id=cid, text=msg)
            conv = get_conversation(cid)
            # If tomorrow is Sunday, agent shifts to Monday with needs_input + pending_json populated
            assert conv["status"] in ("pending_confirm", "needs_input"), f"Failed to propose for '{msg}': status={conv['status']}"
            assert (conv["pending_json"] or {}).get("params", {}).get("slot") == "morning"
            await agent.handle_customer_message(conversation_id=cid, text="Yes")
            assert get_conversation(cid)["status"] == "resolved"

    asyncio.run(run())


def test_incomplete_inputs_only_numbers_only_emoji_and_long_message():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        for idx, msg in enumerate(["tomorrow", "morning", "my address is wrong", "999", "😡", "hi " * 500]):
            awb = f"AWB-INC-{idx}"
            s = await agent.start_conversation(awb=awb, tms_key="k-inc", ndr=_ndr(awb))
            cid = s["conversation"]["id"]
            res = await agent.handle_customer_message(conversation_id=cid, text=msg[:1950])
            assert len(res["messages"]) >= 1
            assert len(list_writes(awb)) == 0

    asyncio.run(run())


def test_unrelated_questions_and_repeated_identical_messages():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)
        s = await agent.start_conversation(awb="AWB-REL-1", tms_key="k-rel", ndr=_ndr("AWB-REL-1"))
        cid = s["conversation"]["id"]

        for q in ("What is the weather today?", "Recommend a good phone"):
            r = await agent.handle_customer_message(conversation_id=cid, text=q)
            assert len(r["messages"]) == 1
            assert len(fake.writes) == 0

        await agent.handle_customer_message(conversation_id=cid, text="Deliver tomorrow afternoon")
        await agent.handle_customer_message(conversation_id=cid, text="Deliver tomorrow afternoon")
        assert len(fake.writes) == 0
        await agent.handle_customer_message(conversation_id=cid, text="Yes")
        await agent.handle_customer_message(conversation_id=cid, text="Yes")
        await agent.handle_customer_message(conversation_id=cid, text="Yes")
        assert len(fake.writes) == 1

    asyncio.run(run())

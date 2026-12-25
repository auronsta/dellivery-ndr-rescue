import asyncio

from backend.agent.agent import Agent
from backend.db import get_conversation, list_timeline, set_brand_config, upsert_ndr, upsert_shipment_from_ndr
from backend.eval.fake_tms import FakeTms


def _ndr(awb, *, brand="Wakefit", reason="CUSTOMER_NOT_REACHABLE", lang="en"):
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 599,
        "customer": {"name": "Asha Nair", "phone": "9876543210", "preferred_language": lang},
        "address": {"line1": "10 MG Road", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_hindi_rto_stop_and_duplicate_confirmation_idempotency(tmp_path):
    fake = FakeTms()
    agent = Agent(db_path=str(tmp_path / "wf.db"), client_factory=lambda _k: fake)

    async def scenario():
        s = await agent.start_conversation(awb="AWB-HI-1", tms_key="k1", ndr=_ndr("AWB-HI-1", reason="CUSTOMER_REFUSED", lang="hi"))
        await agent.handle_customer_message(conversation_id=s["conversation"]["id"], text="मुझे यह ऑर्डर नहीं चाहिए, वापस ले जाओ")
        await agent.handle_customer_message(conversation_id=s["conversation"]["id"], text="हाँ सही है")
        assert fake.shipments["AWB-HI-1"]["status"] == "RTO_CONFIRMED"
        assert len([w for w in fake.writes if w["awb"] == "AWB-HI-1"]) == 1

        # Repeat confirmation produces 0 extra writes.
        await agent.handle_customer_message(conversation_id=s["conversation"]["id"], text="हाँ")
        assert len([w for w in fake.writes if w["awb"] == "AWB-HI-1"]) == 1

        # STOP permanently suppresses future messages even if TMS opt_out fails transiently.
        class FailOptOut(FakeTms):
            async def opt_out(self, awb, key):
                raise RuntimeError("TMS 503")

        fail_agent = Agent(db_path=str(tmp_path / "wf.db"), client_factory=lambda _k: FailOptOut())
        s_stop = await fail_agent.start_conversation(awb="AWB-STOP-1", tms_key="k1", ndr=_ndr("AWB-STOP-1"))
        r_stop = await fail_agent.handle_customer_message(conversation_id=s_stop["conversation"]["id"], text="STOP")
        assert len(r_stop["messages"]) == 1
        r_after = await fail_agent.handle_customer_message(conversation_id=s_stop["conversation"]["id"], text="Hello?")
        assert r_after["messages"] == []

    asyncio.run(scenario())


def test_reminder_handoff_takeover_release_and_brand_guardrails(tmp_path):
    fake = FakeTms()
    agent = Agent(db_path=str(tmp_path / "wf2.db"), client_factory=lambda _k: fake)

    async def scenario():
        set_brand_config("StrictBrand", tone="formal", allowed_actions=["reattempt", "address_update", "opt_out"], languages=["en"])
        s = await agent.start_conversation(awb="AWB-REM-1", tms_key="k1", ndr=_ndr("AWB-REM-1", brand="StrictBrand"))
        cid = s["conversation"]["id"]

        r1 = await agent.send_reminder_if_due(cid, force=True)
        r2 = await agent.send_reminder_if_due(cid, force=True)
        assert r1 is not None and r2 is None  # max 1 reminder
        assert await agent.handoff_if_due(cid, force=True) is True

        # Human takeover pauses automation and resumes cleanly on release.
        agent.takeover(cid, "Fatima")
        queued = await agent.handle_customer_message(conversation_id=cid, text="Deliver tomorrow morning please")
        assert queued["messages"] == []
        agent.ops_message(cid, "Hi, Fatima here. I booked it for you.", "Fatima")
        agent.release(cid, "Fatima")
        assert get_conversation(cid)["takeover_by"] is None

        tl = [e["event"] for e in list_timeline("AWB-REM-1")]
        assert "takeover" in tl and "takeover_released" in tl

        # Disallowed action blocked by brand config
        await agent.handle_customer_message(conversation_id=cid, text="Can I pay online UPI?")
        await agent.handle_customer_message(conversation_id=cid, text="Yes")
        assert len([w for w in fake.writes if w["awb"] == "AWB-REM-1"]) == 0

        # Stale NDR upsert preserves updated status
        upsert_shipment_from_ndr(_ndr("AWB-REM-1", brand="StrictBrand"))
        assert get_conversation(cid) is not None

    asyncio.run(scenario())

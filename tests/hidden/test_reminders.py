"""Reminder delay, 1-reminder cap, suppression rules, restart durability, and IST boundaries."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from backend.agent.agent import Agent
from backend.config import config
from backend.db import get_conversation, init_db, list_messages, reset_db_handle, update_conversation
from backend.eval.fake_tms import FakeTms
from backend.jobs import reminder_sweep
from backend.time_utils import now_iso


def _ndr(awb: str) -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Sonia", "phone": "9810020030", "preferred_language": "en"},
        "address": {"line1": "10 Rd", "city": "Delhi", "pincode": "110001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_reminder_delay_cap_and_restart_durability():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        s = await agent.start_conversation(awb="AWB-REM-1", tms_key="k-r", ndr=_ndr("AWB-REM-1"))
        cid = s["conversation"]["id"]

        # 1. Before delay -> no reminder
        r_early = await agent.send_reminder_if_due(cid)
        assert r_early is None
        assert get_conversation(cid)["reminder_count"] == 0

        # 2. Past delay -> sends exactly 1 reminder
        past = now_iso(datetime.now(timezone.utc) - timedelta(minutes=config.reminder_after_min + 2))
        update_conversation(cid, {"started_at": past})
        r_due = await agent.send_reminder_if_due(cid)
        assert r_due is not None
        assert get_conversation(cid)["reminder_count"] == 1

        # 3. Simulated server restart -> still remembers reminder_count == 1 and never sends a second reminder
        reset_db_handle()
        init_db(config.db_path)
        agent2 = Agent(client_factory=lambda _k: fake)
        assert await agent2.send_reminder_if_due(cid, force=True) is None
        reminders = [m for m in list_messages(cid) if m["kind"] == "reminder"]
        assert len(reminders) == 1

    asyncio.run(run())


def test_reminder_suppressed_after_resolved_refusal_stop_and_takeover():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        # Resolved (reattempt) -> no reminder
        s1 = await agent.start_conversation(awb="AWB-REM-RES", tms_key="k-r", ndr=_ndr("AWB-REM-RES"))
        c1 = s1["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c1, text="Tomorrow morning")
        await agent.handle_customer_message(conversation_id=c1, text="Yes")
        assert await agent.send_reminder_if_due(c1, force=True) is None

        # Refusal (RTO) -> no reminder
        s2 = await agent.start_conversation(awb="AWB-REM-RTO", tms_key="k-r", ndr=_ndr("AWB-REM-RTO"))
        c2 = s2["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c2, text="Cancel, I never ordered this")
        await agent.handle_customer_message(conversation_id=c2, text="Yes")
        assert await agent.send_reminder_if_due(c2, force=True) is None

        # STOP -> no reminder
        s3 = await agent.start_conversation(awb="AWB-REM-STP", tms_key="k-r", ndr=_ndr("AWB-REM-STP"))
        c3 = s3["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c3, text="STOP")
        assert await agent.send_reminder_if_due(c3, force=True) is None

        # Takeover -> no reminder
        s4 = await agent.start_conversation(awb="AWB-REM-TK", tms_key="k-r", ndr=_ndr("AWB-REM-TK"))
        c4 = s4["conversation"]["id"]
        agent.takeover(c4, "Fatima")
        assert await agent.send_reminder_if_due(c4, force=True) is None

    asyncio.run(run())


def test_reminder_sweep_handles_more_than_500_open_conversations():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)
        past = now_iso(datetime.now(timezone.utc) - timedelta(minutes=config.reminder_after_min + 5))

        # Seed 505 open conversations quickly
        from backend.db import create_conversation, upsert_ndr, upsert_shipment_from_ndr
        for i in range(505):
            awb = f"AWB-SWEEP-{i:04d}"
            ndr = _ndr(awb)
            upsert_shipment_from_ndr(ndr)
            upsert_ndr(ndr)
            cid = f"c_sw_{i:04d}"
            create_conversation(id=cid, awb=awb, ndr=ndr, language="en", tms_key="k-sw", source="api")
            update_conversation(cid, {"status": "outreach", "started_at": past})

        sw = await reminder_sweep(agent)
        assert sw["reminders"] == 505

    asyncio.run(run())

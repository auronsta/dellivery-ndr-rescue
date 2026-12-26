"""Concurrency, race-condition, and duplicate-execution tests."""

from __future__ import annotations

import asyncio
import concurrent.futures

from backend.agent.agent import Agent
from backend.db import get_conversation, list_writes, update_conversation
from backend.eval.fake_tms import FakeTms
from backend.jobs import reminder_sweep
from backend.time_utils import ist_ymd, valid_reattempt_dates


def _ndr(awb: str) -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Neha", "phone": "9810011001", "preferred_language": "en"},
        "address": {"line1": "10 Rd", "city": "Delhi", "pincode": "110001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_concurrent_updates_to_single_and_multiple_conversations():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        # 20 distinct conversations updated concurrently
        starts = await asyncio.gather(
            *(agent.start_conversation(awb=f"AWB-C20-{i}", tms_key="k-c", ndr=_ndr(f"AWB-C20-{i}")) for i in range(20))
        )
        cids = [s["conversation"]["id"] for s in starts]
        await asyncio.gather(*(agent.handle_customer_message(conversation_id=c, text="Tomorrow morning") for c in cids))
        await asyncio.gather(*(agent.handle_customer_message(conversation_id=c, text="Yes") for c in cids))
        assert all(get_conversation(c)["status"] == "resolved" for c in cids)
        assert len(fake.writes) == 20

        # 5 concurrent confirmations on a single conversation -> 1 TMS write
        s1 = await agent.start_conversation(awb="AWB-C1-RACE", tms_key="k-c", ndr=_ndr("AWB-C1-RACE"))
        cid1 = s1["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=cid1, text="Tomorrow evening")
        await asyncio.gather(*(agent.handle_customer_message(conversation_id=cid1, text="Yes confirm") for _ in range(5)))
        assert len(list_writes("AWB-C1-RACE")) == 1

    asyncio.run(run())


def test_customer_reply_racing_with_handoff_if_due_never_overwrites_reply():
    async def run():
        class SlowExtractAgent(Agent):
            pass

        fake = FakeTms()
        agent = SlowExtractAgent(client_factory=lambda _k: fake)
        s = await agent.start_conversation(awb="AWB-HO-RACE", tms_key="k-ho", ndr=_ndr("AWB-HO-RACE"))
        cid = s["conversation"]["id"]
        # Mark reminder already sent 30 minutes ago so handoff_if_due thinks it's due
        update_conversation(cid, {"reminder_count": 1, "reminder_sent_at": "2020-01-01T00:00:00.000Z"})

        # Customer message and handoff_if_due race concurrently
        valid_day = valid_reattempt_dates(ist_ymd())[0]
        res_msg, res_ho = await asyncio.gather(
            agent.handle_customer_message(conversation_id=cid, text=f"Deliver {valid_day} morning"),
            agent.handoff_if_due(cid),
        )
        conv = get_conversation(cid)
        # Because customer replied, handoff MUST NOT mark outcome_action='no_reply' or clobber pending_confirm!
        assert conv["last_customer_message_at"] is not None
        assert conv["outcome_action"] != "no_reply"
        assert conv["status"] == "pending_confirm"

    asyncio.run(run())


def test_duplicate_scheduler_reminder_sweeps_send_at_most_one_reminder():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)
        s = await agent.start_conversation(awb="AWB-REM-CONC", tms_key="k-r", ndr=_ndr("AWB-REM-CONC"))
        cid = s["conversation"]["id"]
        update_conversation(cid, {"started_at": "2020-01-01T00:00:00.000Z"})

        sweeps = await asyncio.gather(*(reminder_sweep(agent) for _ in range(5)))
        total_sent = sum(sw["reminders"] for sw in sweeps)
        assert total_sent == 1
        assert get_conversation(cid)["reminder_count"] == 1

    asyncio.run(run())

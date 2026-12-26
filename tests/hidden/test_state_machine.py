"""State machine transitions, revisions after confirmation, mid-flow STOP, and restart resumption."""

from __future__ import annotations

import asyncio

from backend.agent.agent import Agent
from backend.config import config
from backend.db import get_conversation, init_db, list_writes, reset_db_handle
from backend.eval.fake_tms import FakeTms
from backend.time_utils import ist_ymd, valid_reattempt_dates


def _ndr(awb: str, reason: str = "CUSTOMER_NOT_REACHABLE") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 599,
        "customer": {"name": "Deepak Rao", "phone": "9810002222", "preferred_language": "en"},
        "address": {"line1": "10 Main St", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Bed", "qty": 1}],
    }


def test_state_machine_change_slot_after_confirm_and_refuse_after_agreeing():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        s = await agent.start_conversation(awb="AWB-SM-1", tms_key="k-sm", ndr=_ndr("AWB-SM-1"))
        cid = s["conversation"]["id"]
        assert get_conversation(cid)["status"] == "outreach"

        # 1. Incomplete -> needs_input
        await agent.handle_customer_message(conversation_id=cid, text="Tomorrow")
        assert get_conversation(cid)["status"] == "needs_input"

        # 2. Complete -> pending_confirm
        await agent.handle_customer_message(conversation_id=cid, text="Morning")
        assert get_conversation(cid)["status"] == "pending_confirm"

        # 3. Confirm -> resolved + reattempt write
        await agent.handle_customer_message(conversation_id=cid, text="Yes")
        c = get_conversation(cid)
        assert c["status"] == "resolved" and c["outcome_action"] == "reattempt"
        assert len(list_writes("AWB-SM-1")) == 1

        # 4. Change slot after already resolved -> proposes new slot & executes on confirm
        await agent.handle_customer_message(conversation_id=cid, text="Actually change it to day after tomorrow evening")
        assert get_conversation(cid)["status"] == "pending_confirm"
        await agent.handle_customer_message(conversation_id=cid, text="Yes confirm")
        c2 = get_conversation(cid)
        assert c2["status"] == "resolved"
        assert (c2["outcome_json"] or {}).get("slot") == "evening"
        assert len(list_writes("AWB-SM-1")) == 2

        # 5. Refuse after agreeing -> proposes RTO & executes on confirm
        await agent.handle_customer_message(conversation_id=cid, text="Cancel it, I don't want the order")
        assert get_conversation(cid)["status"] == "pending_confirm"
        await agent.handle_customer_message(conversation_id=cid, text="Yes cancel it")
        c3 = get_conversation(cid)
        assert c3["status"] == "resolved" and c3["outcome_action"] == "rto"
        assert len(list_writes("AWB-SM-1")) == 3

    asyncio.run(run())


def test_stop_mid_workflow_and_server_restart_resumption():
    async def run():
        fake = FakeTms()
        agent1 = Agent(client_factory=lambda _k: fake)

        valid_day = valid_reattempt_dates(ist_ymd())[0]
        s = await agent1.start_conversation(awb="AWB-SM-RST", tms_key="k-sm", ndr=_ndr("AWB-SM-RST"))
        cid = s["conversation"]["id"]
        await agent1.handle_customer_message(conversation_id=cid, text=f"{valid_day} afternoon")
        assert get_conversation(cid)["status"] == "pending_confirm"

        # Simulate server restart (dispose DB handle & construct fresh Agent)
        reset_db_handle()
        init_db(config.db_path)
        agent2 = Agent(client_factory=lambda _k: fake)

        # Resume and confirm pending_json cleanly from DB
        await agent2.handle_customer_message(conversation_id=cid, text="Yes")
        assert get_conversation(cid)["status"] == "resolved"
        assert len(list_writes("AWB-SM-RST")) == 1

        # STOP mid-workflow on a fresh conversation cancels pending proposal immediately
        s2 = await agent2.start_conversation(awb="AWB-SM-STOP", tms_key="k-sm", ndr=_ndr("AWB-SM-STOP"))
        cid2 = s2["conversation"]["id"]
        await agent2.handle_customer_message(conversation_id=cid2, text=f"{valid_day} morning")
        assert get_conversation(cid2)["status"] == "pending_confirm"
        await agent2.handle_customer_message(conversation_id=cid2, text="STOP")
        c_stop = get_conversation(cid2)
        assert c_stop["status"] == "opted_out" and c_stop["pending_json"] is None
        assert [w["action"] for w in list_writes("AWB-SM-STOP")] == ["opt_out"]

        # Further messages suppressed
        r_after = await agent2.handle_customer_message(conversation_id=cid2, text="Deliver tomorrow morning")
        assert r_after["messages"] == []
        assert len(list_writes("AWB-SM-STOP")) == 1

    asyncio.run(run())

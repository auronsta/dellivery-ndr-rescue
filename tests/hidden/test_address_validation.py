"""Address and pincode adversarial validation tests (TMS fail-closed, spacing, incomplete addresses)."""

from __future__ import annotations

import asyncio

from hypothesis import given, settings, strategies as st

from backend.agent.agent import Agent
from backend.agent.policy import decide, extract_pincode
from backend.db import get_conversation, list_writes
from backend.eval.fake_tms import FakeTms


def _ndr(awb: str = "AWB-ADR-1") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "ADDRESS_ISSUE",
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Meera Iyer", "phone": "9810011223", "preferred_language": "en"},
        "address": {"line1": "10 Old Rd", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Lamp", "qty": 1}],
    }


def test_spaced_pincodes_and_invalid_lengths():
    assert extract_pincode("My pincode is 560 038")["value"] == "560038"
    assert extract_pincode("560 038")["validFormat"] is True
    for bad in ("56003", "5600381", "56003A", "pin 1234"):
        ext = extract_pincode(bad)
        assert ext is None or ext["validFormat"] is False


def test_tms_pincode_outage_never_claims_serviceability():
    class DownPinTms(FakeTms):
        async def check_pincode(self, pincode: str):
            raise RuntimeError("TMS /v1/pincodes unavailable")

    async def run():
        agent = Agent(client_factory=lambda _k: DownPinTms())
        s = await agent.start_conversation(awb="AWB-PIN-DOWN", tms_key="k-pin", ndr=_ndr("AWB-PIN-DOWN"))
        cid = s["conversation"]["id"]
        res = await agent.handle_customer_message(
            conversation_id=cid,
            text="Flat 22B, Indiranagar 2nd Stage, near Metro, 560038",
        )
        # Must NOT propose/confirm address as serviceable when TMS verification failed
        conv = get_conversation(cid)
        assert conv["status"] != "pending_confirm"
        assert len(list_writes("AWB-PIN-DOWN")) == 0
        txt = res["messages"][0]["text"].lower()
        assert "your new address is" not in txt and "serviceable" not in txt

    asyncio.run(run())


def test_missing_house_number_or_pincode_only_turn_and_unserviceable_pin():
    async def run():
        fake = FakeTms(reject_pincodes=["999999"])
        agent = Agent(client_factory=lambda _k: fake)

        # Turn 1: standalone 6-digit pincode when ADDRESS_ISSUE asks for full address (doesn't fall back)
        s1 = await agent.start_conversation(awb="AWB-ADR-PIN1", tms_key="k-adr", ndr=_ndr("AWB-ADR-PIN1"))
        c1 = s1["conversation"]["id"]
        r1 = await agent.handle_customer_message(conversation_id=c1, text="560038")
        assert get_conversation(c1)["status"] == "needs_input"
        assert len(fake.writes) == 0

        # Address without house/flat number -> asks for complete address with house number
        s2 = await agent.start_conversation(awb="AWB-ADR-NOHN", tms_key="k-adr", ndr=_ndr("AWB-ADR-NOHN"))
        c2 = s2["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c2, text="Indiranagar, Bengaluru 560038")
        assert get_conversation(c2)["status"] == "needs_input"
        assert len(fake.writes) == 0

        # Valid complete address with unserviceable pincode 999999 -> rejected, then pincode-only correction -> proposed -> confirmed
        s3 = await agent.start_conversation(awb="AWB-ADR-UNSVC", tms_key="k-adr", ndr=_ndr("AWB-ADR-UNSVC"))
        c3 = s3["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c3, text="Flat 14, Park View, near Metro, 999999")
        assert get_conversation(c3)["status"] == "needs_input"
        await agent.handle_customer_message(conversation_id=c3, text="Sorry pincode is 560038")
        assert get_conversation(c3)["status"] == "pending_confirm"
        await agent.handle_customer_message(conversation_id=c3, text="Yes confirm")
        assert get_conversation(c3)["status"] == "resolved"
        assert len(list_writes("AWB-ADR-UNSVC")) == 1

    asyncio.run(run())


@settings(max_examples=30, derandomize=True, deadline=None)
@given(pin=st.text(alphabet="0123456789ABCDEF ", min_size=1, max_size=10))
def test_property_invalid_pincodes_never_reach_tms_update(pin: str):
    cleaned = pin.replace(" ", "")
    if len(cleaned) == 6 and cleaned.isdigit():
        return  # valid 6-digit format tested separately

    async def check():
        d = await decide(
            conv={"id": "c_p", "awb": "AWB-P", "brand": "Wakefit", "pending_json": None},
            shipment={"address_city": "Bengaluru"},
            ndr=None,
            text=f"Flat 10, MG Road, {pin}",
            extraction={"intent": "address_update", "address": {"line1": "Flat 10, MG Road", "landmark": "", "pincode": cleaned}, "rawText": f"Flat 10, MG Road, {pin}"},
            lang="en",
            check_pincode=lambda _p: asyncio.sleep(0, result={"valid": False, "serviceable": False}),
        )
        assert d["type"] != "execute" and d["status"] != "pending_confirm"

    asyncio.run(check())

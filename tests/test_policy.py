import asyncio

from backend.agent.extract import local_extraction
from backend.agent.policy import decide
from backend.agent.templates import template
from backend.time_utils import add_days, is_sunday


async def _pin_ok(pin):
    return {"pincode": pin, "valid": True, "serviceable": pin != "999999"}


def test_abuse_with_stop_closes_politely_without_write():
    msg = "Useless idiots, stop wasting my time"
    ext = local_extraction(msg, None, "en", "2026-12-25")
    d = asyncio.run(decide(conv={"brand": "Wakefit"}, shipment=None, ndr=None, text=msg, extraction={**ext, "rawText": msg}, lang="en", check_pincode=_pin_ok, today="2026-12-25"))
    assert d["status"] == "closed"
    assert d["write"] is None
    assert d["outcome"]["action"] == "close_politely"


def test_standalone_stop_executes_opt_out():
    msg = "STOP"
    ext = local_extraction(msg, None, "en", "2026-12-25")
    d = asyncio.run(decide(conv={"brand": "Wakefit"}, shipment=None, ndr=None, text=msg, extraction={**ext, "rawText": msg}, lang="en", check_pincode=_pin_ok, today="2026-12-25"))
    assert d["status"] == "opted_out"
    assert d["write"]["action"] == "opt_out"


def test_sunday_reattempt_shifts_to_monday():
    today = "2026-12-26"  # Saturday
    assert is_sunday(add_days(today, 1))
    msg = "Deliver tomorrow morning please"
    ext = local_extraction(msg, None, "en", today)
    d = asyncio.run(decide(conv={"brand": "Wakefit"}, shipment=None, ndr=None, text=msg, extraction={**ext, "rawText": msg}, lang="en", check_pincode=_pin_ok, today=today))
    assert d["status"] == "needs_input"
    assert d["template"]["key"] == "date_invalid"
    assert d["pending"]["params"]["date"] == "2026-12-28"


def test_bad_pincode_rejected_and_address_confirm_clean():
    msg = "Flat 4B, Lake View Road, near SBI ATM, 999999"
    ext = local_extraction(msg, None, "en", "2026-12-25")
    d1 = asyncio.run(decide(conv={"brand": "Wakefit"}, shipment={"address_city": "Bengaluru"}, ndr=None, text=msg, extraction={**ext, "rawText": msg}, lang="en", check_pincode=_pin_ok, today="2026-12-25"))
    assert d1["template"]["key"] == "bad_pincode"
    assert d1["status"] == "needs_input"

    msg2 = "Sorry, 560038"
    ext2 = local_extraction(msg2, d1["pending"], "en", "2026-12-25")
    d2 = asyncio.run(decide(conv={"brand": "Wakefit", "pending_json": d1["pending"]}, shipment={"address_city": "Bengaluru"}, ndr=None, text=msg2, extraction={**ext2, "rawText": msg2}, lang="en", check_pincode=_pin_ok, today="2026-12-25"))
    assert d2["status"] == "pending_confirm"
    assert d2["pending"]["params"]["pincode"] == "560038"

    rendered = template("address_confirm", "en", {"line1": "10 Main St", "landmark": "", "city": "Pune", "pincode": "411001"})
    assert "near" not in rendered


def test_tamil_deny_clears_pending():
    pending = {"type": "reattempt", "params": {"date": "2026-12-26", "slot": "morning"}}
    d = asyncio.run(decide(conv={"brand": "Wakefit", "pending_json": pending}, shipment=None, ndr=None, text="வேண்டாம்", extraction={"intent": "deny", "rawText": "வேண்டாம்"}, lang="ta", check_pincode=_pin_ok, today="2026-12-25"))
    assert d["clearPending"] is True
    assert d["write"] is None

"""Delivery slot, IST timezone, year rollover, and invalid date validation tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from backend.agent.policy import decide, parse_date_from_text
from backend.lang import slot_from_text
from backend.time_utils import add_days, is_sunday, is_valid_reattempt_date, ist_ymd


def _conv() -> dict:
    return {"id": "c_dt", "awb": "AWB-DT", "brand": "Wakefit", "pending_json": None}


def test_year_rollover_dd_mm_and_invalid_calendar_dates():
    # Today is Dec 30, 2026 (Wednesday). Customer asks for "01/01" -> Jan 1, 2027 (+2 days, valid!)
    today = "2026-12-30"
    parsed = parse_date_from_text("Deliver on 01/01 morning", today=today)
    assert parsed == "2027-01-01"
    assert is_valid_reattempt_date(parsed, today) is True

    # Impossible calendar dates must not parse as valid dates or crash
    for bad in ("31/02", "99/99", "2026-02-30", "00/12"):
        p = parse_date_from_text(f"Deliver on {bad} morning", today="2026-12-26")
        assert p is None or not is_valid_reattempt_date(p, "2026-12-26")


def test_ist_midnight_boundary_and_sunday_rejection():
    # 2026-12-26 19:00 UTC is 2026-12-27 00:30 IST (Sunday!)
    dt_utc = datetime(2026, 12, 26, 19, 0, 0, tzinfo=timezone.utc)
    today_ist = ist_ymd(dt_utc)
    assert today_ist == "2026-12-27"
    assert is_sunday(today_ist) is True
    assert is_valid_reattempt_date(today_ist, today_ist) is False

    async def check():
        d = await decide(
            conv=_conv(),
            shipment=None,
            ndr=None,
            text="Deliver today morning",
            extraction={"intent": "reattempt", "day_offset": 0, "slot": "morning", "rawText": "Deliver today morning"},
            lang="en",
            check_pincode=lambda _p: asyncio.sleep(0, result={"valid": True, "serviceable": True}),
            today=today_ist,
        )
        assert d["timelineEvent"] == "date_rejected"
        assert d["pending"]["params"]["date"] == "2026-12-28"

    asyncio.run(check())


def test_past_and_beyond_three_days_and_time_to_slot_mapping():
    today = "2026-12-26"  # Saturday

    async def run():
        async def noop_pin(_p):
            return {"valid": True, "serviceable": True}

        # Past date rejected
        d_past = await decide(
            conv=_conv(),
            shipment=None,
            ndr=None,
            text="Deliver 2026-12-20 morning",
            extraction={"intent": "reattempt", "date": "2026-12-20", "slot": "morning", "rawText": "Deliver 2026-12-20 morning"},
            lang="en",
            check_pincode=noop_pin,
            today=today,
        )
        assert d_past["timelineEvent"] == "date_rejected"
        assert is_valid_reattempt_date(d_past["pending"]["params"]["date"], today)

        # +4 days rejected
        far = add_days(today, 4)
        d_far = await decide(
            conv=_conv(),
            shipment=None,
            ndr=None,
            text=f"Deliver {far} evening",
            extraction={"intent": "reattempt", "date": far, "slot": "evening", "rawText": f"Deliver {far} evening"},
            lang="en",
            check_pincode=noop_pin,
            today=today,
        )
        assert d_far["timelineEvent"] == "date_rejected"
        assert is_valid_reattempt_date(d_far["pending"]["params"]["date"], today)

    asyncio.run(run())

    # Clock times map to standard slots without inventing slots
    assert slot_from_text("10 am") == "morning"
    assert slot_from_text("2:30 pm") == "afternoon"
    assert slot_from_text("18:00") == "evening"
    assert slot_from_text("7 pm") == "evening"
    assert slot_from_text("midnight 12am") is None


def test_house_number_slash_not_misread_as_date():
    # Address like Flat 12/4 must not be misinterpreted as April 12 date
    assert parse_date_from_text("Address is Flat 12/4, Sector 5, 560038", today="2026-12-26") is None


@settings(max_examples=40, derandomize=True, deadline=None)
@given(offset=st.integers(min_value=-30, max_value=30))
def test_property_reattempt_window_invariants(offset: int):
    today = "2026-12-26"
    cand = add_days(today, offset)
    valid = is_valid_reattempt_date(cand, today)
    if 0 <= offset <= 3 and not is_sunday(cand):
        assert valid is True
    else:
        assert valid is False

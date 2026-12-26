"""Idempotency, lost-write reconciliation (including Unicode), and duplicate-write prevention tests."""

from __future__ import annotations

import asyncio
import json

import httpx

from backend.db import create_write, get_write, list_writes
from backend.eval.fake_tms import FakeTms
from backend.tms.client import TmsClient
from backend.tms.rate_limit import RateLimiter
from backend.tms.write_service import execute_write, idempotency_key_for, matches_action


def test_unicode_address_reconciliation_does_not_falsely_match():
    p1 = {"line1": "मकान 12, सेक्टर 5", "pincode": "110001"}
    snap_different = {"address": {"line1": "फ्लैट 99, अलग पता", "pincode": "110001"}}
    snap_same = {"address": {"line1": "मकान 12 सेक्टर 5", "pincode": "110001"}}

    assert matches_action("address_update", p1, snap_different) is False
    assert matches_action("address_update", p1, snap_same) is True


def test_unknown_write_reconciles_via_get_before_reposting():
    post_calls = {"n": 0}
    get_calls = {"n": 0}
    payload = {"date": "2026-12-26", "slot": "morning", "note": "retry check"}
    awb = "AWB-IDEM-UNK"
    key = idempotency_key_for(awb, "reattempt", payload)

    # Seed an existing 'unknown' ledger entry (e.g. from previous lost response)
    create_write(id="w_unk_1", conversation_id="c_u1", awb=awb, action="reattempt", payload=payload, idempotency_key=key)
    from backend.db import update_write
    update_write(key, {"status": "unknown", "attempts": 1})

    async def sender(method, url, headers, body):
        if method == "POST":
            post_calls["n"] += 1
            return 500, {}, "{}"
        get_calls["n"] += 1
        return 200, {}, json.dumps({"awb": awb, "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "morning"}})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-idem",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=2,
        http_sender=sender,
    )
    res = asyncio.run(execute_write(client=client, conversation_id="c_u1", awb=awb, action="reattempt", payload=payload))
    assert res["recovered"] is True
    assert get_calls["n"] == 1
    assert post_calls["n"] == 0
    assert get_write(key)["status"] == "success"


def test_lost_write_after_successful_tms_mutation_reconciles_without_double_post():
    state = {"mutated": False, "posts": 0, "gets": 0}
    payload = {"date": "2026-12-28", "slot": "evening", "note": "lost resp"}

    async def sender(method, url, headers, body):
        if method == "POST":
            state["posts"] += 1
            state["mutated"] = True
            raise httpx.ReadTimeout("response dropped after server committed")
        state["gets"] += 1
        if state["mutated"]:
            return 200, {}, json.dumps({"awb": "AWB-LOST-1", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-28", "slot": "evening"}})
        return 200, {}, json.dumps({"awb": "AWB-LOST-1", "status": "NDR"})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-lost",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=1,
        http_sender=sender,
    )
    res = asyncio.run(execute_write(client=client, conversation_id="c_lost", awb="AWB-LOST-1", action="reattempt", payload=payload))
    assert res["recovered"] is True
    assert state["posts"] == 1 and state["gets"] == 1
    assert len(list_writes("AWB-LOST-1")) == 1
    assert list_writes("AWB-LOST-1")[0]["status"] == "success"

    # Re-running execute_write with same payload is deduped with 0 network calls
    res2 = asyncio.run(execute_write(client=client, conversation_id="c_lost", awb="AWB-LOST-1", action="reattempt", payload=payload))
    assert res2["deduped"] is True
    assert state["posts"] == 1

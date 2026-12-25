import asyncio
import json
import time

import pytest

from backend.db import create_write, get_write
from backend.tms.client import TmsClient, TmsError
from backend.tms.rate_limit import RateLimiter
from backend.tms.write_service import execute_write, idempotency_key_for, matches_action, retry_unknown_writes


def test_rate_limiter_enforces_budget():
    clock = [1000.0]
    lim = RateLimiter(capacity=2, per_minute=60, now_ms=lambda: clock[0])
    assert lim.reserve("k1") == 0
    assert lim.reserve("k1") == 0
    wait = lim.reserve("k1")
    assert wait > 0
    clock[0] += 1000.0
    assert lim.reserve("k1") == 0


def test_tms_client_retries_429_500_malformed_and_paginates():
    calls = {"n": 0, "pages": 0}

    async def fake_sender(method, url, headers, body):
        calls["n"] += 1
        if "/v1/ndr" in url:
            if calls["n"] == 1:
                return 429, {"retry-after": "0"}, "{}"
            if calls["n"] == 2:
                return 500, {}, "upstream crash"
            if calls["n"] == 3:
                return 200, {}, "{bad-json"
            calls["pages"] += 1
            if "page=1" in url:
                return 200, {}, json.dumps({"data": [{"ndr_id": "N1", "awb": "A1"}], "next_page": 2})
            return 200, {}, json.dumps({"data": [{"ndr_id": "N2", "awb": "A2"}], "next_page": None})
        return 404, {}, "{}"

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k",
        limiter=RateLimiter(capacity=100, per_minute=600),
        http_sender=fake_sender,
    )
    rows = asyncio.run(client.get_all_ndrs())
    assert [r["awb"] for r in rows] == ["A1", "A2"]
    assert calls["pages"] == 2


def test_tms_client_requires_idempotency_key():
    client = TmsClient(base_url="https://tms.example", api_key="k")
    with pytest.raises(TmsError) as exc:
        asyncio.run(client.reattempt("AWB1", {"date": "2026-12-26", "slot": "morning"}, ""))
    assert exc.value.code == "MISSING_IDEMPOTENCY_KEY"


def test_execute_write_recovers_lost_response_via_get():
    calls = {"post": 0, "get": 0}

    class LostResponseClient:
        async def reattempt(self, awb, payload, key):
            calls["post"] += 1
            raise TmsError("socket hang up", status=502, code="UPSTREAM", retryable=True)

        async def get_shipment(self, awb):
            calls["get"] += 1
            return {"awb": awb, "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "morning"}}

    res = asyncio.run(
        execute_write(
            client=LostResponseClient(),
            conversation_id="c1",
            awb="AWB-LOST-1",
            action="reattempt",
            payload={"date": "2026-12-26", "slot": "morning"},
        )
    )
    assert res["recovered"] is True
    assert calls["post"] == 1
    assert calls["get"] == 1

    # Re-executing the same write dedupes cleanly with 0 network calls.
    res2 = asyncio.run(
        execute_write(
            client=LostResponseClient(),
            conversation_id="c1",
            awb="AWB-LOST-1",
            action="reattempt",
            payload={"date": "2026-12-26", "slot": "morning"},
        )
    )
    assert res2["deduped"] is True
    assert calls["post"] == 1


def test_retry_unknown_writes_reconciles_with_get_first():
    payload = {"date": "2026-12-26", "slot": "morning", "note": "recover"}
    key = idempotency_key_for("AWB-GF-1", "reattempt", payload)
    old_iso = "2020-01-01T00:00:00.000Z"
    create_write(id="w_gf", conversation_id="c_gf", awb="AWB-GF-1", action="reattempt", payload=payload, idempotency_key=key, now=old_iso)

    posts = {"n": 0}

    class RepairClient:
        async def get_shipment(self, awb):
            return {"awb": awb, "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "morning"}}

        async def reattempt(self, *args):
            posts["n"] += 1
            return {}

    repaired = asyncio.run(retry_unknown_writes(client=RepairClient(), stale_ms=1000))
    assert len(repaired) == 1 and repaired[0]["recovered"] is True
    assert posts["n"] == 0
    assert get_write(key)["status"] == "success"


def test_matches_action_variants():
    assert matches_action("prepaid", {}, {"payment_mode": "PREPAID_PENDING"}) is True
    assert matches_action("rto", {}, {"status": "RTO_CONFIRMED"}) is True
    assert matches_action("opt_out", {}, {"opted_out": True}) is True
    assert matches_action("address_update", {"pincode": "560038", "line1": "10 MG Rd"}, {"address": {"pincode": "560038", "line1": "10 MG Rd"}}) is True

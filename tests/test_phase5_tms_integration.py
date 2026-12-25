"""Phase 5 comprehensive TMS fault-injection, rate-limit, reconciliation, and confirmation-safety tests."""

from __future__ import annotations

import asyncio
from email.utils import formatdate
import json
import time

import httpx
import pytest

from backend.agent.agent import Agent
from backend.db import get_conversation, get_write, list_messages, list_timeline, list_writes
from backend.tms.client import TmsClient, TmsError
from backend.tms.rate_limit import RateLimiter
from backend.tms.write_service import execute_write, idempotency_key_for, retry_unknown_writes


@pytest.fixture
def fast_sleep(monkeypatch):
    async def _no_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)


def test_rate_limiter_never_exceeds_30_requests_per_60s():
    clock = [0.0]
    lim = RateLimiter(capacity=30, per_minute=30, now_ms=lambda: clock[0])

    # Consume all 30 initial requests at t=0
    for _ in range(30):
        assert lim.reserve("k-rate") == 0

    # Even 10s later (token bucket alone would refill 5 tokens!), rolling 60s window blocks #31
    clock[0] = 10000.0
    wait_at_10s = lim.reserve("k-rate")
    assert wait_at_10s == 50000

    # At t=59999ms, 31st request is STILL blocked
    clock[0] = 59999.0
    assert lim.reserve("k-rate") == 1

    # At t=60000ms, the 60s window rotates cleanly and admits the request
    clock[0] = 60000.0
    assert lim.reserve("k-rate") == 0


@pytest.mark.parametrize(
    "status_code,headers,body,expected_attempts",
    [
        (429, {"Retry-After": "0"}, '{"error":{"code":"RATE_LIMITED"}}', 2),
        (429, {"Retry-After": formatdate(time.time() - 1, usegmt=True)}, "{}", 2),
        (500, {}, "internal server error", 2),
        (502, {}, "bad gateway", 2),
        (503, {}, '{"error":{"code":"UNAVAILABLE"}}', 2),
    ],
)
def test_tms_client_retries_429_and_5xx_variants(fast_sleep, status_code, headers, body, expected_attempts):
    calls = {"n": 0}

    async def sender(method, url, req_headers, req_body):
        calls["n"] += 1
        if calls["n"] == 1:
            return status_code, headers, body
        return 200, {}, json.dumps({"awb": "AWB-OK", "status": "NDR"})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-retry",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=4,
        http_sender=sender,
    )
    snap = asyncio.run(client.get_shipment("AWB-OK"))
    assert snap["awb"] == "AWB-OK"
    assert calls["n"] == expected_attempts


@pytest.mark.parametrize(
    "exc_factory,expected_code",
    [
        (lambda: httpx.ReadTimeout("read timed out"), "NETWORK"),
        (lambda: httpx.ConnectError("connection interrupted"), "NETWORK"),
        (lambda: httpx.RemoteProtocolError("peer closed connection"), "NETWORK"),
    ],
)
def test_tms_client_retries_timeout_and_network_interruption(fast_sleep, exc_factory, expected_code):
    attempts = {"n": 0}

    async def flaky_sender(method, url, req_headers, req_body):
        attempts["n"] += 1
        raise exc_factory()

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-net",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=3,
        http_sender=flaky_sender,
    )
    with pytest.raises(TmsError) as err:
        asyncio.run(client.get_shipment("AWB-NET"))
    assert attempts["n"] == 3
    assert err.value.code == expected_code
    assert err.value.retryable is True


def test_tms_client_malformed_json_empty_read_and_invalid_api_key(fast_sleep):
    calls = {"n": 0}

    async def bad_json_sender(method, url, req_headers, req_body):
        calls["n"] += 1
        return 200, {}, "{not valid json"

    client_bad = TmsClient(
        base_url="https://tms.example",
        api_key="k-badjson",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=3,
        http_sender=bad_json_sender,
    )
    with pytest.raises(TmsError) as err:
        asyncio.run(client_bad.get_shipment("AWB-J"))
    assert calls["n"] == 3 and err.value.code == "MALFORMED_RESPONSE" and err.value.retryable is True

    # Empty read response returns None without crashing or retrying
    async def empty_read_sender(method, url, req_headers, req_body):
        return 200, {}, ""

    client_empty = TmsClient(
        base_url="https://tms.example",
        api_key="k-empty",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=3,
        http_sender=empty_read_sender,
    )
    assert asyncio.run(client_empty.get_ndr_page(page=1)) is None

    # Invalid API key (401) fails fast with retryable=False (zero retries!)
    key_calls = {"n": 0}

    async def auth_fail_sender(method, url, req_headers, req_body):
        key_calls["n"] += 1
        return 401, {}, json.dumps({"error": {"code": "UNAUTHORIZED", "message": "Invalid API key"}})

    client_auth = TmsClient(
        base_url="https://tms.example",
        api_key="wrong-key",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=5,
        http_sender=auth_fail_sender,
    )
    with pytest.raises(TmsError) as auth_err:
        asyncio.run(client_auth.get_shipment("AWB-AUTH"))
    assert key_calls["n"] == 1
    assert auth_err.value.status == 401 and auth_err.value.retryable is False


@pytest.mark.parametrize(
    "action,payload,snapshot_patch",
    [
        ("reattempt", {"date": "2026-12-26", "slot": "morning", "note": "p5"}, {"status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "morning"}}),
        ("address_update", {"line1": "22 MG Road", "landmark": "Metro", "city": "Bengaluru", "pincode": "560001"}, {"address": {"line1": "22 MG Road", "pincode": "560001"}}),
        ("prepaid", {}, {"payment_mode": "PREPAID_PENDING"}),
        ("rto", {"reason": "Customer declined"}, {"status": "RTO_CONFIRMED"}),
        ("opt_out", {}, {"opted_out": True}),
    ],
)
def test_empty_write_and_lost_write_reconciled_via_get(fast_sleep, action, payload, snapshot_patch):
    # First: HTTP 200 empty response "" on POST triggers GET reconciliation & verifies before marking success
    get_calls = {"n": 0}
    post_headers_seen = []

    async def empty_write_sender(method, url, req_headers, req_body):
        if method == "POST":
            post_headers_seen.append(req_headers.get("Idempotency-Key"))
            return 200, {}, ""
        get_calls["n"] += 1
        return 200, {}, json.dumps({"awb": f"AWB-EMP-{action}", **snapshot_patch})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-emp",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=2,
        http_sender=empty_write_sender,
    )
    res = asyncio.run(
        execute_write(
            client=client,
            conversation_id=f"c_emp_{action}",
            awb=f"AWB-EMP-{action}",
            action=action,
            payload=payload,
        )
    )
    expected_key = idempotency_key_for(f"AWB-EMP-{action}", action, payload)
    assert res["recovered"] is True
    assert get_calls["n"] == 1
    assert post_headers_seen == [expected_key]
    assert get_write(expected_key)["status"] == "success"


def test_unknown_outcome_and_customer_never_confirmed_before_verification(fast_sleep):
    # Simulate POST 503 AND GET 503 -> outcome is genuinely unknown; customer MUST NOT get confirmation!
    async def failing_sender(method, url, req_headers, req_body):
        return 503, {}, '{"error":{"code":"OUTAGE"}}'

    failing_client = TmsClient(
        base_url="https://tms.example",
        api_key="k-outage",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=2,
        http_sender=failing_sender,
    )
    agent = Agent(client_factory=lambda _k: failing_client)
    ndr = {
        "ndr_id": "NDR-UNK-1",
        "awb": "AWB-UNK-1",
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Riya Sen", "phone": "9811112222", "preferred_language": "en"},
        "address": {"line1": "15 Park St", "city": "Kolkata", "pincode": "700016"},
        "items": [{"name": "Pillow", "qty": 1}],
    }

    async def flow():
        s = await agent.start_conversation(awb="AWB-UNK-1", tms_key="k-outage", ndr=ndr)
        cid = s["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=cid, text="Deliver tomorrow morning")
        reply = await agent.handle_customer_message(conversation_id=cid, text="Yes confirm")
        return cid, reply["messages"]

    cid, msgs = asyncio.run(flow())
    reply_text = " ".join(m["text"].lower() for m in msgs)
    assert "confirmed" not in reply_text
    assert "scheduled" not in reply_text
    assert "couldn't update our system" in reply_text
    assert "our team will call you shortly" in reply_text

    conv = get_conversation(cid)
    assert conv["status"] == "handoff"
    writes = list_writes("AWB-UNK-1")
    assert len(writes) == 1 and writes[0]["status"] == "unknown"
    events = [e["event"] for e in list_timeline("AWB-UNK-1")]
    assert "tms_write_started" in events and "tms_write_failed" in events
    assert "tms_write_succeeded" not in events
    assert all(m["kind"] != "resolution" for m in list_messages(cid))

    # Recovery worker later resolves the unknown write cleanly via GET without another POST
    post_calls_during_repair = {"n": 0}

    async def recovered_get_sender(method, url, req_headers, req_body):
        if method == "POST":
            post_calls_during_repair["n"] += 1
            return 500, {}, "unexpected post"
        return 200, {}, json.dumps({
            "awb": "AWB-UNK-1",
            "status": "REATTEMPT_SCHEDULED",
            "next_attempt": json.loads(writes[0]["payload"]),
        })

    repair_client = TmsClient(
        base_url="https://tms.example",
        api_key="k-outage",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=2,
        http_sender=recovered_get_sender,
    )
    repaired = asyncio.run(retry_unknown_writes(client=repair_client, stale_ms=0))
    assert len(repaired) == 1 and repaired[0]["recovered"] is True
    assert post_calls_during_repair["n"] == 0
    assert get_write(writes[0]["idempotency_key"])["status"] == "success"

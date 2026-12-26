"""Exhaustive TMS HTTP status, network, pagination, Retry-After, and rate-limit fault simulation."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from backend.tms.client import DEFAULT_BACKOFF_MS, TmsClient, TmsError
from backend.tms.rate_limit import RateLimiter


@pytest.fixture
def capture_sleep(monkeypatch):
    sleeps: list[float] = []

    async def _fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)
    return sleeps


@pytest.mark.parametrize("status_code", [200, 201, 202])
def test_tms_accepts_2xx_variants(capture_sleep, status_code):
    async def sender(method, url, headers, body):
        return status_code, {}, json.dumps({"awb": "AWB-2XX", "status": "REATTEMPT_SCHEDULED"})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-2xx",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        http_sender=sender,
    )
    res = asyncio.run(client.reattempt("AWB-2XX", {"date": "2026-12-26", "slot": "morning"}, "idem-1"))
    assert res["status"] == "REATTEMPT_SCHEDULED"
    assert capture_sleep == []


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 409, 422])
def test_tms_4xx_non_retryable_fails_fast(capture_sleep, status_code):
    calls = {"n": 0}

    async def sender(method, url, headers, body):
        calls["n"] += 1
        return status_code, {}, json.dumps({"error": {"code": f"E{status_code}", "message": "Client error"}})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-4xx",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=5,
        http_sender=sender,
    )
    with pytest.raises(TmsError) as exc:
        asyncio.run(client.get_shipment("AWB-4XX"))
    assert calls["n"] == 1
    assert exc.value.status == status_code
    assert exc.value.retryable is False


@pytest.mark.parametrize("status_code", [408, 429, 500, 502, 503, 504])
def test_tms_retryable_statuses_and_backoff_upper_bound(capture_sleep, status_code):
    calls = {"n": 0}

    async def sender(method, url, headers, body):
        calls["n"] += 1
        return status_code, {"Retry-After": "99999"}, json.dumps({"error": {"code": "TEMP"}})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-5xx",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=6,
        http_sender=sender,
    )
    with pytest.raises(TmsError) as exc:
        asyncio.run(client.get_shipment("AWB-5XX"))
    assert calls["n"] == 6
    assert exc.value.retryable is True
    # Every backoff or Retry-After sleep must be bounded (<= 65s even on malicious Retry-After: 99999)
    assert all(s <= 65.0 for s in capture_sleep)
    if status_code != 429:
        assert max(capture_sleep) <= (DEFAULT_BACKOFF_MS[-1] + 300) / 1000.0


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: httpx.ConnectTimeout("connect timeout"),
        lambda: httpx.ReadTimeout("read timeout"),
        lambda: httpx.RemoteProtocolError("connection reset by peer"),
    ],
)
def test_tms_network_exceptions_preserve_idempotency_key(capture_sleep, exc_factory):
    seen_keys: list[str | None] = []

    async def sender(method, url, headers, body):
        seen_keys.append(headers.get("Idempotency-Key"))
        if len(seen_keys) < 3:
            raise exc_factory()
        return 200, {}, json.dumps({"awb": "AWB-NET-1", "status": "REATTEMPT_SCHEDULED"})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-net",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=4,
        http_sender=sender,
    )
    res = asyncio.run(client.reattempt("AWB-NET-1", {"date": "2026-12-26", "slot": "morning"}, "idem-stable-key"))
    assert res["status"] == "REATTEMPT_SCHEDULED"
    assert seen_keys == ["idem-stable-key", "idem-stable-key", "idem-stable-key"]


def test_tms_pagination_anomalies_and_cycle_guard(capture_sleep):
    # Broken cyclic next_page=1 must terminate without infinite loop
    calls = {"n": 0}

    async def cyclic_sender(method, url, headers, body):
        calls["n"] += 1
        return 200, {}, json.dumps({"data": [{"awb": "AWB-P1", "ndr_id": "N1"}], "next_page": 1})

    client = TmsClient(
        base_url="https://tms.example",
        api_key="k-page",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        http_sender=cyclic_sender,
    )
    rows = asyncio.run(client.get_all_ndrs())
    assert len(rows) == 1 and calls["n"] == 1

    # Empty or unexpected pagination structure fails safely
    async def weird_sender(method, url, headers, body):
        return 200, {}, json.dumps({"unexpected": True})

    client2 = TmsClient(
        base_url="https://tms.example",
        api_key="k-page2",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        http_sender=weird_sender,
    )
    assert asyncio.run(client2.get_all_ndrs()) == []


def test_tms_rate_limiter_strictly_caps_30_per_minute():
    clock = [0.0]
    lim = RateLimiter(capacity=30, per_minute=30, now_ms=lambda: clock[0])
    admitted = 0
    for i in range(45):
        if lim.reserve("tenant-key") == 0:
            admitted += 1
        clock[0] += 1000.0  # 1 request/sec for 45 seconds (< 60s)
    assert admitted == 30

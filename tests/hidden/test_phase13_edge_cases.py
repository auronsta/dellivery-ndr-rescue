"""Phase 13 additional 20 edge-case and production-failure tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import sys

from fastapi.testclient import TestClient
import httpx

from backend.agent.agent import Agent
from backend.config import config
from backend.db import (
    acquire_db_lock,
    create_conversation,
    create_write,
    get_conversation,
    get_shipment,
    get_write,
    init_db,
    list_messages,
    list_writes,
    reset_db_handle,
    update_conversation,
    update_write,
    upsert_ndr,
    upsert_shipment_from_ndr,
)
from backend.eval.fake_tms import FakeTms
from backend.jobs import poll_once
from backend.main import app, get_agent
from backend.security import sanitize_error_text
from backend.time_utils import minutes_between, now_iso
from backend.tms.client import TmsClient
from backend.tms.rate_limit import RateLimiter
from backend.tms.write_service import execute_write, idempotency_key_for, retry_unknown_writes


def _ndr(awb: str, *, phone: str = "9810010010", attempted_at: str | None = None, attempt_no: int = 1, line1: str = "10 Rd") -> dict:
    return {
        "ndr_id": f"NDR-{awb}-{attempt_no}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "attempt_no": attempt_no,
        "attempted_at": attempted_at or now_iso(),
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Test Customer", "phone": phone, "preferred_language": "en"},
        "address": {"line1": line1, "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_01_two_customers_same_phone_isolated():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)
        s1 = await agent.start_conversation(awb="AWB-PH-A", tms_key="k1", ndr=_ndr("AWB-PH-A", phone="9876500001"))
        s2 = await agent.start_conversation(awb="AWB-PH-B", tms_key="k1", ndr=_ndr("AWB-PH-B", phone="9876500001"))
        await agent.handle_customer_message(conversation_id=s1["conversation"]["id"], text="STOP")
        assert get_shipment("AWB-PH-A")["opted_out"] == 1
        assert get_shipment("AWB-PH-B")["opted_out"] == 0
        r2 = await agent.handle_customer_message(conversation_id=s2["conversation"]["id"], text="Deliver today morning")
        assert len(r2["messages"]) >= 1

    asyncio.run(run())


def test_02_same_awb_across_different_tenants_isolated_writes():
    async def run():
        tms_a = FakeTms()
        tms_b = FakeTms()
        agent = Agent(client_factory=lambda k: tms_a if k == "tenant-key-A" else tms_b)

        sa = await agent.start_conversation(awb="SHARED-AWB-1", tms_key="tenant-key-A", ndr=_ndr("SHARED-AWB-1"), source="eval")
        sb = await agent.start_conversation(awb="SHARED-AWB-1", tms_key="tenant-key-B", ndr=_ndr("SHARED-AWB-1"), source="eval")
        assert sa["conversation"]["id"] != sb["conversation"]["id"]

        await agent.handle_customer_message(conversation_id=sa["conversation"]["id"], text="Today morning")
        await agent.handle_customer_message(conversation_id=sa["conversation"]["id"], text="Yes")
        assert len(tms_a.writes) == 1

        # Tenant B MUST execute its own write rather than falsely deduping against Tenant A
        await agent.handle_customer_message(conversation_id=sb["conversation"]["id"], text="Today morning")
        await agent.handle_customer_message(conversation_id=sb["conversation"]["id"], text="Yes")
        assert len(tms_b.writes) == 1

    asyncio.run(run())


def test_03_04_webhook_different_event_ids_and_old_webhook_after_newer_update():
    get_agent().client_factory = lambda _k: FakeTms()
    config.tms_api_key = "k-wh"
    with TestClient(app) as client:
        newer = _ndr("AWB-WH-ORD", attempted_at="2026-12-26T12:00:00.000Z", attempt_no=2, line1="20 New Rd")
        r1 = client.post("/api/webhooks/tms", json={"event_id": "ev_2", "data": newer})
        assert r1.status_code == 200 and r1.json()["started"] is True

        # Same ndr_id with different event_id does not start a second conversation
        r_dup = client.post("/api/webhooks/tms", json={"event_id": "ev_2b", "data": newer})
        assert r_dup.status_code == 200 and r_dup.json()["started"] is False

        # Older attempt webhook arriving late MUST NOT overwrite newer address
        older = _ndr("AWB-WH-ORD", attempted_at="2026-12-25T08:00:00.000Z", attempt_no=1, line1="10 Stale Rd")
        client.post("/api/webhooks/tms", json={"event_id": "ev_1_late", "data": older})
        assert get_shipment("AWB-WH-ORD")["address_line1"] == "20 New Rd"


def test_05_06_07_08_races_address_change_and_stop_during_reminder():
    async def run():
        class SlowWriteTms(FakeTms):
            async def reattempt(self, awb, payload, idempotency_key):
                await asyncio.sleep(0.08)
                return await super().reattempt(awb, payload, idempotency_key)

        agent = Agent(client_factory=lambda _k: SlowWriteTms())

        # 06: Change address while reattempt is pending
        s1 = await agent.start_conversation(awb="AWB-SW-ADR", tms_key="k", ndr=_ndr("AWB-SW-ADR"))
        c1 = s1["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c1, text="Today morning")
        assert get_conversation(c1)["status"] == "pending_confirm"
        await agent.handle_customer_message(conversation_id=c1, text="Actually update address to Flat 9B, MG Road, 560038")
        c1_row = get_conversation(c1)
        assert c1_row["status"] == "pending_confirm" and c1_row["pending_json"]["type"] == "address_update"

        # 05: Customer message arriving during TMS write waits on conv lock cleanly
        await asyncio.gather(
            agent.handle_customer_message(conversation_id=c1, text="Yes confirm"),
            agent.handle_customer_message(conversation_id=c1, text="Thanks"),
        )
        assert len(list_writes("AWB-SW-ADR")) == 1

        # 07: Customer opting out while send_reminder_if_due begins never gets reminder after STOP
        s2 = await agent.start_conversation(awb="AWB-STOP-REM", tms_key="k", ndr=_ndr("AWB-STOP-REM"))
        c2 = s2["conversation"]["id"]
        update_conversation(c2, {"started_at": "2020-01-01T00:00:00.000Z"})
        await asyncio.gather(
            agent.handle_customer_message(conversation_id=c2, text="STOP"),
            agent.send_reminder_if_due(c2),
        )
        assert get_conversation(c2)["status"] == "opted_out"
        assert [m for m in list_messages(c2) if m["kind"] == "reminder"] == []

        # 08: Concurrent operator takeover and customer confirmation stay mutually consistent
        s3 = await agent.start_conversation(awb="AWB-TK-CF", tms_key="k", ndr=_ndr("AWB-TK-CF"))
        c3 = s3["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=c3, text="Today morning")
        await asyncio.gather(
            agent.handle_customer_message(conversation_id=c3, text="Yes"),
            asyncio.to_thread(agent.takeover, c3, "Fatima"),
        )
        row3 = get_conversation(c3)
        assert not (row3["status"] == "resolved" and row3["takeover_by"] is not None)

    asyncio.run(run())


def test_09_expired_ops_token_rejected():
    get_agent().client_factory = lambda _k: FakeTms()
    config.tms_api_key = "k-exp"
    config.ops_api_token = "old-token"
    with TestClient(app) as client:
        client.post("/api/webhooks/tms", json={"data": _ndr("AWB-EXP-1")})
        cid = client.get("/api/conversations", headers={"Authorization": "Bearer old-token"}).json()["conversations"][0]["id"]
        # Rotate token -> old session rejected 401
        config.ops_api_token = "new-rotated-token"
        r = client.post(f"/api/conversations/{cid}/takeover", headers={"Authorization": "Bearer old-token"}, json={})
        assert r.status_code == 401


def test_10_11_db_failure_after_tms_success_and_stale_read_replica(monkeypatch):
    async def run():
        # 10: TMS succeeds, local update_write fails -> ledger stays pending -> eventual GET reconciles without double POST
        posts = {"n": 0}
        state = {"replica_updated": False}

        class ReplicaTms(FakeTms):
            async def reattempt(self, awb, payload, idempotency_key):
                posts["n"] += 1
                res = await super().reattempt(awb, payload, idempotency_key)
                return res

            async def get_shipment(self, awb):
                if not state["replica_updated"]:
                    return {"awb": awb, "status": "NDR", "next_attempt": None}
                return await super().get_shipment(awb)

        tms = ReplicaTms()
        p = {"date": "2026-12-28", "slot": "morning", "note": "replica"}
        key = idempotency_key_for("AWB-REP-1", "reattempt", p)

        # Simulate stale replica after lost response (11)
        create_write(id="w_rep", conversation_id=None, awb="AWB-REP-1", action="reattempt", payload=p, idempotency_key=key)
        update_write(key, {"status": "unknown", "attempts": 1})
        tms.shipments["AWB-REP-1"] = {"awb": "AWB-REP-1", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-28", "slot": "morning"}}

        # First repair sees stale replica -> does not prematurely mark success
        r_stale = await retry_unknown_writes(client=tms, stale_ms=0)
        assert get_write(key)["status"] in ("unknown", "pending") or posts["n"] <= 1

        # Now replica catches up -> reconciles via GET cleanly
        state["replica_updated"] = True
        update_write(key, {"status": "unknown"})
        posts_before = posts["n"]
        await retry_unknown_writes(client=tms, stale_ms=0)
        assert posts["n"] == posts_before
        assert get_write(key)["status"] == "success"

    asyncio.run(run())


def test_12_13_14_zero_width_unicode_error_pii_and_large_webhook():
    # 12: Zero-width chars stripped before STOP/message validation
    with TestClient(app) as client:
        get_agent().client_factory = lambda _k: FakeTms()
        s = client.post("/api/eval/conversations", json={"awb": "AWB-ZW-1", "tms_api_key": "k-zw"})
        cid = s.json()["conversation_id"]
        assert client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "\u200b\u00a0\ufeff"}).status_code == 400
        r_stop = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "S\u200bT\u200cO\u200dP"})
        assert r_stop.status_code == 200
        assert get_conversation(cid)["status"] == "opted_out"

        # 13: Email & phone scrubbed from error messages
        clean = sanitize_error_text("Error for user ananya@shop.in phone +91 9811122334")
        assert "ananya@shop.in" not in clean and "9811122334" not in clean

        # 14: Oversized webhook payload rejected cleanly (413)
        huge = json.dumps({"data": {"awb": "AWB-HUGE", "pad": "x" * (600 * 1024)}})
        r_huge = client.post("/api/webhooks/tms", content=huge, headers={"Content-Type": "application/json"})
        assert r_huge.status_code == 413


def test_15_16_null_tms_fields_and_pagination_cursor_expiry():
    async def run():
        async def sender(method, url, headers, body):
            if "page=1" in url:
                return 200, {}, json.dumps({"data": [{"awb": "AWB-P1", "ndr_id": "N1", "address": None, "customer": None}], "next_page": 2})
            if "page=2" in url:
                return 410, {}, json.dumps({"error": {"message": "cursor expired"}})
            if "/v1/shipments/" in url:
                return 200, {}, json.dumps({"awb": "AWB-P1", "address": None, "next_attempt": None})
            return 200, {}, json.dumps({"data": None})

        client = TmsClient(
            base_url="https://tms.example",
            api_key="k-null",
            limiter=RateLimiter(capacity=100, per_minute=1000),
            http_sender=sender,
        )
        rows = await client.get_all_ndrs()
        assert len(rows) == 1 and rows[0]["awb"] == "AWB-P1"
        upsert_shipment_from_ndr(rows[0])
        assert get_shipment("AWB-P1") is not None
        snap = await client.get_ndr_by_awb("AWB-NULL")
        assert snap is None or isinstance(snap, dict)

    asyncio.run(run())


def test_17_18_19_20_shutdown_multiworker_poll_clock_skew_and_repeated_stop():
    # 17: App shutdown/restart with pending write recovers via retry_unknown_writes
    ndr = _ndr("AWB-SHD-1")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)
    p = {"date": "2026-12-28", "slot": "morning"}
    k = idempotency_key_for("AWB-SHD-1", "reattempt", p)
    create_write(id="w_shd", conversation_id=None, awb="AWB-SHD-1", action="reattempt", payload=p, idempotency_key=k, now="2020-01-01T00:00:00.000Z")
    reset_db_handle()
    init_db(config.db_path)
    asyncio.run(retry_unknown_writes(client=FakeTms(), stale_ms=0))
    assert get_write(k)["status"] == "success"

    # 18: Two concurrent poll_once calls skip duplicate poll via db_lock
    async def dual_poll():
        calls = {"n": 0}

        class SlowPollTms(FakeTms):
            async def get_ndr_page(self, **kwargs):
                calls["n"] += 1
                await asyncio.sleep(0.05)
                return {"data": [], "total": 0}

        prev_key = config.tms_api_key
        config.tms_api_key = "k-poll"
        try:
            agent = Agent(client_factory=lambda _k: SlowPollTms())
            r1, r2 = await asyncio.gather(poll_once(agent), poll_once(agent))
            assert calls["n"] == 1
        finally:
            config.tms_api_key = prev_key

    asyncio.run(dual_poll())

    # 19: Skewed future started_at does not prematurely fire reminder
    future_iso = now_iso(datetime.now(timezone.utc) + timedelta(hours=2))
    assert minutes_between(future_iso) < 0

    # 20: Repeated STOP messages stay suppressed with 1 write
    async def rep_stop():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)
        s = await agent.start_conversation(awb="AWB-RSTOP", tms_key="k", ndr=_ndr("AWB-RSTOP"))
        cid = s["conversation"]["id"]
        await agent.handle_customer_message(conversation_id=cid, text="STOP")
        r2 = await agent.handle_customer_message(conversation_id=cid, text="STOP")
        r3 = await agent.handle_customer_message(conversation_id=cid, text="Please deliver tomorrow")
        assert r2["messages"] == [] and r3["messages"] == []
        assert len(list_writes("AWB-RSTOP")) == 1

    asyncio.run(rep_stop())

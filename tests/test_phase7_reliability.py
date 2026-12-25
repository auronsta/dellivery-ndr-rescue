"""Phase 7 reliability, concurrency, crash recovery, and PostgreSQL interruption tests."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, text

from backend.agent.agent import Agent
from backend.config import config
from backend.db import (
    acquire_db_lock,
    create_conversation,
    create_write,
    get_conversation,
    get_db,
    get_write,
    init_db,
    list_messages,
    list_timeline,
    list_writes,
    reset_db_handle,
    update_write,
    upsert_ndr,
    upsert_shipment_from_ndr,
)
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent, reset_agent
from backend.tms.client import TmsClient
from backend.tms.rate_limit import RateLimiter
from backend.tms.write_service import execute_write, idempotency_key_for, retry_unknown_writes

PG_TEST_URL = os.environ.get("TEST_POSTGRES_URL", "postgresql://anurag@localhost:5432/dellivery_ndr_test")
PG_CTL = "/opt/homebrew/opt/postgresql@16/bin/pg_ctl"
PG_DATA = "/opt/homebrew/var/postgresql@16"


def _sa_pg(url: str) -> str:
    return url.replace("postgresql://", "postgresql+psycopg://", 1) if url.startswith("postgresql://") else url


def _pg_reachable(url: str) -> bool:
    try:
        eng = create_engine(_sa_pg(url), future=True)
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
        eng.dispose()
        return True
    except Exception:
        return False


def _sample_ndr(awb: str, reason: str = "CUSTOMER_NOT_REACHABLE", brand: str = "Wakefit") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 599,
        "customer": {"name": "Neha Verma", "phone": "9812345678", "preferred_language": "en"},
        "address": {"line1": "24 MG Road", "landmark": "Metro", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


@pytest.fixture
def pg_clean(monkeypatch):
    if not _pg_reachable(PG_TEST_URL):
        pytest.skip("PostgreSQL test database is not reachable")
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    config.db_url = PG_TEST_URL
    config.db_path = PG_TEST_URL
    reset_db_handle()
    reset_agent()
    alembic_cfg = AlembicConfig(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    init_db(PG_TEST_URL)
    yield
    reset_db_handle()
    reset_agent()


def test_simultaneous_customers_and_duplicate_webhooks_and_eval_repeats(pg_clean):
    fake = FakeTms()

    class MultiTms(FakeTms):
        async def get_ndr_by_awb(self, awb: str):
            return _sample_ndr(awb)

    tms_double = MultiTms()
    get_agent().client_factory = lambda _k: tms_double
    config.tms_api_key = "k-rel"

    async def run_concurrent():
        # 1. 12 distinct customers start + reply simultaneously
        awbs = [f"AWB-SIM-{i}" for i in range(12)]
        starts = await asyncio.gather(*(get_agent().start_conversation(awb=a, tms_key="k-rel", ndr=_sample_ndr(a)) for a in awbs))
        cids = [s["conversation"]["id"] for s in starts]
        await asyncio.gather(*(get_agent().handle_customer_message(conversation_id=cid, text="Deliver tomorrow morning") for cid in cids))
        await asyncio.gather(*(get_agent().handle_customer_message(conversation_id=cid, text="Yes confirm") for cid in cids))
        return cids

    cids = asyncio.run(run_concurrent())
    assert all(get_conversation(cid)["status"] == "resolved" for cid in cids)
    assert len(tms_double.writes) == 12

    # 2. 10 concurrent duplicate webhooks + 6 concurrent eval starts for same AWB
    with TestClient(app) as client:
        wh_body = {"data": _sample_ndr("AWB-DUP-WH-1")}
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            wh_resps = list(pool.map(lambda _i: client.post("/api/webhooks/tms", json=wh_body), range(10)))
        assert all(r.status_code == 200 for r in wh_resps)
        started_cnt = sum(1 for r in wh_resps if r.json().get("started") is True)
        dup_cnt = sum(1 for r in wh_resps if r.json().get("duplicate") is True)
        assert started_cnt == 1 and dup_cnt == 9

        # Repeated parallel eval starts & parallel confirm turns
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            ev_starts = list(
                pool.map(
                    lambda _i: client.post("/api/eval/conversations", json={"awb": "AWB-EVAL-REP", "tms_api_key": "k-eval"}),
                    range(6),
                )
            )
        assert all(r.status_code == 200 for r in ev_starts)
        ev_cids = {r.json()["conversation_id"] for r in ev_starts}
        assert len(ev_cids) == 1
        ev_cid = next(iter(ev_cids))

        client.post(f"/api/eval/conversations/{ev_cid}/messages", json={"text": "Deliver tomorrow evening"})
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            confirms = list(
                pool.map(lambda _i: client.post(f"/api/eval/conversations/{ev_cid}/messages", json={"text": "Yes confirm"}), range(4))
            )
        assert all(r.status_code == 200 for r in confirms)
        assert len(list_writes("AWB-EVAL-REP")) == 1
        # Live metrics must still reflect only 12 + 1 live conversations, zero eval rows
        assert client.get("/api/metrics").json()["total"] == 13


def test_two_operators_and_overlapping_customer_race(pg_clean):
    ndr = _sample_ndr("AWB-OPS-RACE")
    get_agent().client_factory = lambda _k: FakeTms()
    s = asyncio.run(get_agent().start_conversation(awb="AWB-OPS-RACE", tms_key="k-ops", ndr=ndr))
    cid = s["conversation"]["id"]
    config.ops_api_token = "ops-p7-tok"
    auth = {"Authorization": "Bearer ops-p7-tok"}

    with TestClient(app) as client:
        # Two operators concurrently takeover + send messages + reveal PII on the same conversation
        def op_call(kind: str):
            if kind == "tk1":
                return client.post(f"/api/conversations/{cid}/takeover", headers=auth, json={"agent": "op-alpha"}).status_code
            if kind == "tk2":
                return client.post(f"/api/conversations/{cid}/takeover", headers=auth, json={"agent": "op-beta"}).status_code
            if kind == "msg1":
                return client.post(f"/api/conversations/{cid}/messages", headers=auth, json={"text": "Alpha checking", "agent": "op-alpha"}).status_code
            if kind == "msg2":
                return client.post(f"/api/conversations/{cid}/messages", headers=auth, json={"text": "Beta checking", "agent": "op-beta"}).status_code
            return client.post(f"/api/conversations/{cid}/reveal", headers=auth, json={}).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            codes = list(pool.map(op_call, ["tk1", "tk2", "msg1", "msg2", "rev"]))
        assert all(c == 200 for c in codes)

        msgs = [m["text"] for m in list_messages(cid)]
        assert "Alpha checking" in msgs and "Beta checking" in msgs
        conv_after = get_conversation(cid)
        assert conv_after["status"] == "handoff" and conv_after["takeover_by"] in ("op-alpha", "op-beta")

        # Customer sends message while takeover active -> suppressed, queued for ops
        r_cust = asyncio.run(get_agent().handle_customer_message(conversation_id=cid, text="Deliver tomorrow morning"))
        assert r_cust["messages"] == []
        assert get_conversation(cid)["status"] == "handoff"

        # Now test overlapping slow customer turn vs operator takeover on a fresh conversation!
        async def slow_confirm_vs_takeover():
            s2 = await get_agent().start_conversation(awb="AWB-RACE-2", tms_key="k-ops", ndr=_sample_ndr("AWB-RACE-2"))
            cid2 = s2["conversation"]["id"]
            await get_agent().handle_customer_message(conversation_id=cid2, text="Deliver tomorrow morning")

            class SlowTms(FakeTms):
                async def reattempt(self, awb, payload, idempotency_key):
                    await asyncio.sleep(0.15)
                    return await super().reattempt(awb, payload, idempotency_key)

            get_agent().client_factory = lambda _k: SlowTms()

            async def delayed_takeover():
                await asyncio.sleep(0.03)
                return await asyncio.to_thread(get_agent().takeover, cid2, "op-fast")

            t_cust, _ = await asyncio.gather(
                get_agent().handle_customer_message(conversation_id=cid2, text="Yes confirm"),
                delayed_takeover(),
            )
            c_final = get_conversation(cid2)
            return c_final["status"], c_final["takeover_by"], t_cust

        st, tby, _ = asyncio.run(slow_confirm_vs_takeover())
        # Verify invariant: status and takeover_by MUST remain mutually consistent (never status='resolved' with takeover_by set)
        assert not (st == "resolved" and tby is not None), f"Inconsistent state after race: status={st}, takeover_by={tby}"


def test_concurrent_tms_writes_and_worker_crash_stale_recovery(pg_clean):
    fake = FakeTms()
    # Two concurrent execute_write calls for same payload -> exactly 1 TMS write
    async def dual_writes():
        return await asyncio.gather(
            execute_write(client=fake, conversation_id="c_w1", awb="AWB-CW-1", action="reattempt", payload={"date": "2026-12-26", "slot": "morning"}),
            execute_write(client=fake, conversation_id="c_w1", awb="AWB-CW-1", action="reattempt", payload={"date": "2026-12-26", "slot": "morning"}),
        )

    r1, r2 = asyncio.run(dual_writes())
    assert len(fake.writes) == 1
    assert {r1["deduped"], r2["deduped"]} == {False, True}

    # Simulated worker crash: expired DB lock + stale 'pending' write from 2020
    stale_payload = {"date": "2026-12-26", "slot": "afternoon", "note": "crashed worker"}
    key = idempotency_key_for("AWB-STALE-1", "reattempt", stale_payload)
    create_write(id="w_stale_p7", conversation_id="c_stale", awb="AWB-STALE-1", action="reattempt", payload=stale_payload, idempotency_key=key, now="2020-01-01T00:00:00.000Z")
    assert acquire_db_lock(f"write:{key}", "dead-worker-pid", -1000) is True

    # TMS actually already processed the write before crash -> repair worker steals expired lease & GET-reconciles cleanly!
    post_cnt = {"n": 0}

    class StaleRepairTms:
        async def get_shipment(self, awb):
            return {"awb": awb, "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "afternoon"}}

        async def reattempt(self, *args):
            post_cnt["n"] += 1
            return {}

    repaired = asyncio.run(retry_unknown_writes(client=StaleRepairTms(), stale_ms=1000))
    assert len(repaired) == 1 and repaired[0]["recovered"] is True
    assert post_cnt["n"] == 0
    assert get_write(key)["status"] == "success"


def test_tms_timeout_no_false_confirmation_and_retry_recovery(pg_clean):
    async def timeout_sender(method, url, req_headers, req_body):
        raise httpx.ReadTimeout("simulated TMS read timeout")

    timeout_client = TmsClient(
        base_url="https://tms.example",
        api_key="k-to",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=1,
        http_sender=timeout_sender,
    )
    get_agent().client_factory = lambda _k: timeout_client

    async def flow():
        s = await get_agent().start_conversation(awb="AWB-TO-1", tms_key="k-to", ndr=_sample_ndr("AWB-TO-1"))
        cid = s["conversation"]["id"]
        await get_agent().handle_customer_message(conversation_id=cid, text="Deliver tomorrow morning")
        res = await get_agent().handle_customer_message(conversation_id=cid, text="Yes confirm")
        return cid, res["messages"]

    cid, msgs = asyncio.run(flow())
    txt = " ".join(m["text"].lower() for m in msgs)
    assert "confirmed" not in txt and "scheduled" not in txt
    assert "couldn't update our system" in txt
    assert get_conversation(cid)["status"] == "handoff"
    writes = list_writes("AWB-TO-1")
    assert len(writes) == 1 and writes[0]["status"] == "unknown"

    # Recovery queue succeeds when TMS responds cleanly on GET
    async def ok_get_sender(method, url, req_headers, req_body):
        assert method == "GET"
        return 200, {}, json.dumps({"awb": "AWB-TO-1", "status": "REATTEMPT_SCHEDULED", "next_attempt": json.loads(writes[0]["payload"])})

    rep_client = TmsClient(
        base_url="https://tms.example",
        api_key="k-to",
        limiter=RateLimiter(capacity=100, per_minute=1000),
        max_attempts=1,
        http_sender=ok_get_sender,
    )
    repaired = asyncio.run(retry_unknown_writes(client=rep_client, stale_ms=0))
    assert len(repaired) == 1 and repaired[0]["recovered"] is True
    assert get_write(writes[0]["idempotency_key"])["status"] == "success"


def test_db_restart_recovery_and_app_restart_with_pending_write(pg_clean):
    # Seed a pending stale write + conversation before simulating DB restart AND Uvicorn restart
    ndr = _sample_ndr("AWB-RESTART-1")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)
    conv = create_conversation(id="c_rst_1", awb="AWB-RESTART-1", ndr=ndr, language="en", tms_key="k-rst")
    p = {"date": "2026-12-26", "slot": "morning", "note": "before restart"}
    key = idempotency_key_for("AWB-RESTART-1", "reattempt", p)
    create_write(id="w_rst_1", conversation_id=conv["id"], awb="AWB-RESTART-1", action="reattempt", payload=p, idempotency_key=key, now="2020-01-01T00:00:00.000Z")
    update_write(key, {"status": "unknown", "attempts": 1})

    # 1. Database interruption & auto-recovery latency via pool_pre_ping=True
    if Path(PG_CTL).exists() and Path(PG_DATA).exists():
        t0 = time.monotonic()
        subprocess.run([PG_CTL, "-D", PG_DATA, "restart", "-s"], check=True)
        loaded = get_conversation(conv["id"])
        recovery_ms = round((time.monotonic() - t0) * 1000, 1)
        assert loaded is not None and loaded["id"] == conv["id"]
        assert recovery_ms < 10000

    # 2. Application SIGTERM restart during pending write recovers automatically via startup worker
    env = {
        **os.environ,
        "DATABASE_URL": PG_TEST_URL,
        "DISABLE_BACKGROUND_JOBS": "1",
        "EVAL_HOOKS_ENABLED": "1",
        "OPS_API_TOKEN": "",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8019", "--log-level", "warning"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            try:
                r = httpx.get("http://127.0.0.1:8019/api/health", timeout=1.5)
                if r.status_code == 200:
                    break
            except Exception:
                time.sleep(0.2)
        else:
            pytest.fail("Uvicorn restart check failed to boot on :8019")
        r = httpx.get(f"http://127.0.0.1:8019/api/conversations/{conv['id']}", timeout=3.0)
        assert r.status_code == 200 and r.json()["writes"][0]["status"] == "unknown"
    finally:
        proc.terminate()
        proc.wait(timeout=8)

    # Confirm second start preserves row cleanly and startup/worker repair recovers it when called
    repaired = asyncio.run(retry_unknown_writes(client=FakeTms(), stale_ms=0))
    assert any(x["idempotencyKey"] == key and x["ok"] is True for x in repaired)
    assert get_write(key)["status"] == "success"

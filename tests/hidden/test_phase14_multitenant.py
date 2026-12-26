"""Phase 14 multi-tenant composite (tenant_key_hash, awb) isolation and concurrency tests."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from alembic import command
from alembic.config import Config as AlembicConfig
from backend.config import config
from backend.db import (
    get_db,
    get_shipment,
    init_db,
    key_hash,
    list_ndrs_by_awb,
    list_timeline,
    list_writes,
    reset_db_handle,
    upsert_ndr,
    upsert_shipment_from_ndr,
)
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent, reset_agent
from backend.time_utils import add_days, is_sunday, ist_ymd


class _TenantIsolatedTms(FakeTms):
    def __init__(self, key: str, *, customer_name: str, city: str, pincode: str, serviceable: bool, opted_out: bool = False):
        super().__init__()
        self.api_key = key
        self.serviceable = serviceable
        self._ndr = {
            "ndr_id": f"NDR-SHARED-{key}",
            "awb": "AWB-SHARED-001",
            "brand": "Wakefit" if key == "tenant-key-alpha" else "Mokobara",
            "reason_code": "WRONG_ADDRESS",
            "payment_mode": "COD",
            "cod_amount": 1200,
            "opted_out": opted_out,
            "customer": {"name": customer_name, "phone": "9810011111", "preferred_language": "en"},
            "address": {"line1": "10 Main Rd", "city": city, "pincode": pincode},
            "items": [{"name": "Mattress" if key == "tenant-key-alpha" else "Suitcase", "qty": 1}],
        }
        s = self._ensure("AWB-SHARED-001")
        s["address"] = dict(self._ndr["address"])

    async def get_ndr_by_awb(self, awb: str):
        if awb != "AWB-SHARED-001":
            return None
        return dict(self._ndr)

    async def check_pincode(self, pincode: str):
        return {"pincode": pincode, "valid": len(pincode) == 6, "serviceable": self.serviceable}

    async def opt_out(self, awb: str, idempotency_key: str):
        s = self._ensure(awb)
        self.writes.append({"action": "opt_out", "awb": awb, "payload": {}, "idempotencyKey": idempotency_key})
        s["opted_out"] = True
        return dict(s)


def test_same_awb_across_two_tenants_stays_completely_isolated():
    tms_a = _TenantIsolatedTms("tenant-key-alpha", customer_name="Asha Alpha", city="Bengaluru", pincode="560001", serviceable=False)
    tms_b = _TenantIsolatedTms("tenant-key-beta", customer_name="Vikram Beta", city="Mumbai", pincode="400001", serviceable=True)
    clients = {"tenant-key-alpha": tms_a, "tenant-key-beta": tms_b}
    get_agent().client_factory = lambda k: clients[k]

    next_day = add_days(ist_ymd(), 1)
    tomorrow = add_days(next_day, 1) if is_sunday(next_day) else next_day
    with TestClient(app) as client:
        r_a = client.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-alpha"})
        r_b = client.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-beta"})
        assert r_a.status_code == 200
        assert r_b.status_code == 200
        cid_a = r_a.json()["conversation_id"]
        cid_b = r_b.json()["conversation_id"]
        assert cid_a != cid_b
        # Brand & customer opener must belong to each tenant
        assert "Mattress" in r_a.json()["messages"][0]["text"]
        assert "Suitcase" in r_b.json()["messages"][0]["text"]

        # Pincode cache must be isolated by tenant API key (A says unserviceable for 560099, B says serviceable!)
        res_a = asyncio.run(get_agent().check_pincode(tms_a, "560099"))
        res_b = asyncio.run(get_agent().check_pincode(tms_b, "560099"))
        assert res_a["serviceable"] is False
        assert res_b["serviceable"] is True

        # Opting out Tenant A must not affect Tenant B's shipment or conversation
        m_a = client.post(f"/api/eval/conversations/{cid_a}/messages", json={"text": "STOP"})
        assert m_a.status_code == 200

        # Confirm Tenant B reattempt succeeds independently
        m_b1 = client.post(
            f"/api/eval/conversations/{cid_b}/messages",
            json={"text": f"New address is 22B Baker Street Indiranagar 560099, please retry {tomorrow} morning"},
        )
        assert m_b1.status_code == 200
        assert client.post(f"/api/eval/conversations/{cid_b}/messages", json={"text": "Yes confirm"}).status_code == 200

    tkh_a = key_hash("tenant-key-alpha")
    tkh_b = key_hash("tenant-key-beta")
    ship_a = get_shipment("AWB-SHARED-001", tenant_key_hash=tkh_a)
    ship_b = get_shipment("AWB-SHARED-001", tenant_key_hash=tkh_b)
    assert ship_a is not None and ship_b is not None
    assert ship_a["customer_name"] == "Asha Alpha"
    assert ship_b["customer_name"] == "Vikram Beta"
    assert int(ship_a["opted_out"]) == 1
    assert int(ship_b["opted_out"]) == 0
    assert len(list_ndrs_by_awb("AWB-SHARED-001", tenant_key_hash=tkh_a)) == 1
    assert len(list_ndrs_by_awb("AWB-SHARED-001", tenant_key_hash=tkh_b)) == 1
    assert [w["action"] for w in list_writes("AWB-SHARED-001", tenant_key_hash=tkh_a)] == ["opt_out"]
    assert [w["action"] for w in list_writes("AWB-SHARED-001", tenant_key_hash=tkh_b)] == ["address_update"]
    assert [w["action"] for w in tms_a.writes] == ["opt_out"]
    assert [w["action"] for w in tms_b.writes] == ["address_update"]
    assert any("tms_write_succeeded" == e["event"] for e in list_timeline("AWB-SHARED-001", tenant_key_hash=tkh_b))


def test_ops_console_detail_never_leaks_other_tenant_writes_or_timeline():
    tms_a = _TenantIsolatedTms("tenant-key-alpha", customer_name="Asha Alpha", city="Bengaluru", pincode="560001", serviceable=True)
    tms_b = _TenantIsolatedTms("tenant-key-beta", customer_name="Vikram Beta", city="Mumbai", pincode="400001", serviceable=True)
    clients = {"tenant-key-alpha": tms_a, "tenant-key-beta": tms_b}
    get_agent().client_factory = lambda k: clients[k]

    with TestClient(app) as client:
        cid_a = client.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-alpha"}).json()["conversation_id"]
        cid_b = client.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-beta"}).json()["conversation_id"]
        client.post(f"/api/eval/conversations/{cid_a}/messages", json={"text": "STOP"})

        detail_a = client.get(f"/api/conversations/{cid_a}").json()
        detail_b = client.get(f"/api/conversations/{cid_b}").json()
        assert detail_a["shipment"]["brand"] == "Wakefit"
        assert detail_a["shipment"]["opted_out"] is True
        assert [w["action"] for w in detail_a["writes"]] == ["opt_out"]

        assert detail_b["shipment"]["brand"] == "Mokobara"
        assert detail_b["shipment"]["address_city"] == "Mumbai"
        assert detail_b["shipment"]["opted_out"] is False
        assert detail_b["writes"] == []
        assert all(w["action"] != "opt_out" for w in detail_b["writes"])


def test_concurrent_same_awb_start_across_distinct_tenants():
    tms_a = _TenantIsolatedTms("tenant-key-alpha", customer_name="Asha Alpha", city="Bengaluru", pincode="560001", serviceable=True)
    tms_b = _TenantIsolatedTms("tenant-key-beta", customer_name="Vikram Beta", city="Mumbai", pincode="400001", serviceable=True)
    clients = {"tenant-key-alpha": tms_a, "tenant-key-beta": tms_b}
    get_agent().client_factory = lambda k: clients[k]

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r1, r2 = await asyncio.gather(
                ac.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-alpha"}),
                ac.post("/api/eval/conversations", json={"awb": "AWB-SHARED-001", "tms_api_key": "tenant-key-beta"}),
            )
            return r1, r2

    r1, r2 = asyncio.run(_run())
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["conversation_id"] != r2.json()["conversation_id"]


def test_postgres_multitenant_shared_awb_isolation(monkeypatch):
    pg_url = os.environ.get("TEST_POSTGRES_URL") or "postgresql+psycopg://dellivery:dellivery@localhost:5432/dellivery_ndr_test"
    if not os.environ.get("TEST_POSTGRES_URL"):
        env_url = os.environ.get("DATABASE_URL") or ""
        if env_url.startswith("postgresql"):
            pg_url = f"{env_url.rsplit('/', 1)[0]}/dellivery_ndr_test"

    try:
        import psycopg
        with psycopg.connect(pg_url.replace("+psycopg", ""), connect_timeout=2):
            pass
    except Exception:
        pytest.skip("PostgreSQL test database is not reachable")

    monkeypatch.setenv("DATABASE_URL", pg_url)
    config.db_url = pg_url
    config.db_path = pg_url
    reset_db_handle()
    reset_agent()
    alembic_cfg = AlembicConfig(str(Path(__file__).resolve().parent.parent.parent / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")
    init_db(pg_url)
    from sqlalchemy import text

    try:
        upsert_shipment_from_ndr(
            {
                "ndr_id": "NDR-PG-T1",
                "awb": "AWB-PG-SHARED",
                "brand": "Wakefit",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "customer": {"name": "Tenant One User", "phone": "9000000001"},
                "address": {"line1": "1 First St", "pincode": "560001"},
            },
            tenant_key_hash="tenant_one_hash",
        )
        upsert_ndr(
            {"ndr_id": "NDR-PG-T1", "awb": "AWB-PG-SHARED", "reason_code": "CUSTOMER_NOT_REACHABLE"},
            tenant_key_hash="tenant_one_hash",
        )
        upsert_shipment_from_ndr(
            {
                "ndr_id": "NDR-PG-T2",
                "awb": "AWB-PG-SHARED",
                "brand": "Mokobara",
                "reason_code": "DOOR_LOCKED",
                "customer": {"name": "Tenant Two User", "phone": "9000000002"},
                "address": {"line1": "2 Second St", "pincode": "400001"},
            },
            tenant_key_hash="tenant_two_hash",
        )
        upsert_ndr(
            {"ndr_id": "NDR-PG-T2", "awb": "AWB-PG-SHARED", "reason_code": "DOOR_LOCKED"},
            tenant_key_hash="tenant_two_hash",
        )

        s1 = get_shipment("AWB-PG-SHARED", tenant_key_hash="tenant_one_hash")
        s2 = get_shipment("AWB-PG-SHARED", tenant_key_hash="tenant_two_hash")
        assert s1 is not None and s2 is not None
        assert s1["brand"] == "Wakefit" and s1["customer_name"] == "Tenant One User"
        assert s2["brand"] == "Mokobara" and s2["customer_name"] == "Tenant Two User"
    finally:
        try:
            with get_db().begin() as conn:
                conn.execute(text("DELETE FROM shipments WHERE awb = 'AWB-PG-SHARED'"))
        except Exception:
            pass
        reset_db_handle()

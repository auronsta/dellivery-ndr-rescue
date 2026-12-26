"""Database transaction rollback, constraints, stale lock recovery, and restart durability tests."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.config import config
from backend.db import (
    acquire_db_lock,
    create_conversation,
    create_write,
    get_conversation,
    get_engine,
    get_write,
    init_db,
    release_db_lock,
    reset_db_handle,
    upsert_ndr,
    upsert_shipment_from_ndr,
    with_tx,
)
from backend.eval.fake_tms import FakeTms
from backend.tms.write_service import idempotency_key_for, retry_unknown_writes


def _ndr(awb: str) -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "customer": {"name": "Raj", "phone": "9810010099", "preferred_language": "en"},
        "address": {"line1": "10 Rd", "city": "Pune", "pincode": "411001"},
    }


def test_transaction_rollback_and_constraint_enforcement():
    ndr = _ndr("AWB-DB-1")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)

    # Transaction rollback leaves DB clean
    with pytest.raises(RuntimeError):
        with with_tx():
            create_conversation(id="c_rb_1", awb="AWB-DB-1", ndr=ndr, language="en", tms_key="k-db")
            raise RuntimeError("boom mid-tx")
    assert get_conversation("c_rb_1") is None

    # Foreign key constraint rejects conversation for nonexistent shipment
    with pytest.raises(IntegrityError):
        create_conversation(id="c_fk_bad", awb="NO-SUCH-AWB", ndr=None, language="en", tms_key="k-db")

    # Unique constraint rejects duplicate idempotency_key
    p = {"date": "2026-12-26", "slot": "morning"}
    key = idempotency_key_for("AWB-DB-1", "reattempt", p)
    create_write(id="w_dup_1", conversation_id=None, awb="AWB-DB-1", action="reattempt", payload=p, idempotency_key=key)
    with pytest.raises(IntegrityError):
        create_write(id="w_dup_2", conversation_id=None, awb="AWB-DB-1", action="reattempt", payload=p, idempotency_key=key)


def test_stale_db_lock_and_connection_reset_recovery():
    # Expired lock is preempted cleanly
    assert acquire_db_lock("agent:conv:test", "dead-worker", ttl_ms=-500) is True
    assert acquire_db_lock("agent:conv:test", "live-worker", ttl_ms=10000) is True
    assert acquire_db_lock("agent:conv:test", "other-worker", ttl_ms=10000) is False
    release_db_lock("agent:conv:test", "live-worker")
    assert acquire_db_lock("agent:conv:test", "other-worker", ttl_ms=10000) is True
    release_db_lock("agent:conv:test", "other-worker")

    # Simulate DB connection interruption / engine disposal -> automatic re-init recovers pending work
    ndr = _ndr("AWB-DB-REC")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)
    p = {"date": "2026-12-26", "slot": "morning"}
    key = idempotency_key_for("AWB-DB-REC", "reattempt", p)
    create_write(
        id="w_rec_1",
        conversation_id=None,
        awb="AWB-DB-REC",
        action="reattempt",
        payload=p,
        idempotency_key=key,
        now="2020-01-01T00:00:00.000Z",
    )

    get_engine().dispose()
    reset_db_handle()
    init_db(config.db_path)

    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1

    res = asyncio.run(retry_unknown_writes(client=FakeTms(), stale_ms=0))
    assert any(r["idempotencyKey"] == key and r["ok"] is True for r in res)
    assert get_write(key)["status"] == "success"

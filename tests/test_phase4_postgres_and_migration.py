"""Phase 4 PostgreSQL, Alembic, transaction, concurrency, and SQLite->PostgreSQL parity tests."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from backend.config import config
from backend.db import (
    add_message,
    add_timeline,
    audit_pii,
    create_conversation,
    create_write,
    dialect_name,
    get_conversation,
    get_db,
    get_shipment,
    get_write,
    init_db,
    list_messages,
    list_timeline,
    log_webhook,
    meta_get,
    meta_set,
    reset_db_handle,
    update_write,
    upsert_ndr,
    upsert_shipment_from_ndr,
    with_tx,
)

PG_TEST_URL = os.environ.get("TEST_POSTGRES_URL", "postgresql://anurag@localhost:5432/dellivery_ndr_test")
PG_MIGRATED_URL = os.environ.get("MIGRATED_POSTGRES_URL", "postgresql://anurag@localhost:5432/dellivery_ndr")
SQLITE_SOURCE_PATH = Path("./db/ndr.db")

EXPECTED_TABLES = {
    "shipments",
    "ndr_events",
    "conversations",
    "messages",
    "writes",
    "timeline",
    "brand_config",
    "eval_runs",
    "eval_results",
    "webhook_events",
    "schema_migrations",
    "db_locks",
    "pii_audit",
    "meta",
}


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


def _reset_pg_test_via_alembic(monkeypatch) -> AlembicConfig:
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    config.db_url = PG_TEST_URL
    reset_db_handle()
    alembic_cfg = AlembicConfig(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    init_db(PG_TEST_URL)
    return alembic_cfg


@pytest.fixture
def pg_test_db(monkeypatch):
    if not _pg_reachable(PG_TEST_URL):
        pytest.skip("PostgreSQL test database is not reachable")
    cfg = _reset_pg_test_via_alembic(monkeypatch)
    yield cfg
    reset_db_handle()


def _sample_ndr(awb: str = "AWB-PG-100", ndr_id: str = "NDR-PG-100") -> dict:
    return {
        "ndr_id": ndr_id,
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Phone switched off",
        "attempt_no": 1,
        "payment_mode": "COD",
        "cod_amount": 799,
        "customer": {"name": "Asha Nair", "phone": "9876543210", "preferred_language": "en"},
        "address": {"line1": "12 MG Road", "landmark": "Metro", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_postgres_alembic_schema_constraints_and_indexes(pg_test_db):
    assert dialect_name() == "postgresql"
    engine = get_db()

    with engine.connect() as conn:
        ver = conn.execute(text("SHOW server_version")).scalar()
        assert ver and ver.startswith("16")

        tables = {
            r[0]
            for r in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert EXPECTED_TABLES.issubset(tables)
        assert "alembic_version" in tables

        fk_tables = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT DISTINCT tc.table_name FROM information_schema.table_constraints tc "
                    "WHERE tc.table_schema = 'public' AND tc.constraint_type = 'FOREIGN KEY'"
                )
            ).fetchall()
        }
        assert {"ndr_events", "conversations", "messages", "eval_results"} == fk_tables

        indexes = {
            r[0]
            for r in conn.execute(text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")).fetchall()
        }
        for idx in (
            "idx_conv_open_unique",
            "idx_webhook_hash",
            "idx_conv_status",
            "idx_conv_awb",
            "idx_msg_conv",
            "idx_writes_awb",
            "idx_tl_awb",
        ):
            assert idx in indexes, f"Missing expected PostgreSQL index: {idx}"

    # Verify Alembic downgrade/upgrade round-trip leaves a clean empty then full schema
    reset_db_handle()
    command.downgrade(pg_test_db, "base")
    with engine.connect() as conn:
        remaining = {
            r[0]
            for r in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert not (EXPECTED_TABLES & remaining)

    command.upgrade(pg_test_db, "head")
    init_db(PG_TEST_URL)
    with get_db().connect() as conn:
        restored = {
            r[0]
            for r in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
        assert EXPECTED_TABLES.issubset(restored)


def test_postgres_fk_unique_transactions_and_rollback(pg_test_db):
    # Foreign key violation: NDR pointing to missing shipment must fail with IntegrityError
    with pytest.raises(IntegrityError):
        with with_tx() as conn:
            conn.execute(
                text(
                    "INSERT INTO ndr_events (ndr_id, awb, reason_code, raw, created_at) "
                    "VALUES ('NDR-ORPHAN', 'AWB-DOES-NOT-EXIST', 'OTHER', '{}', '2026-12-25T00:00:00Z')"
                )
            )

    # Outer transaction rollback when exception is raised
    with pytest.raises(RuntimeError):
        with with_tx():
            meta_set("pg_rollback_probe", "should_not_persist")
            raise RuntimeError("boom")
    assert meta_get("pg_rollback_probe") is None

    # Nested SAVEPOINT rollback inside outer with_tx preserves outer writes
    with with_tx():
        meta_set("pg_outer_keep", "yes")
        with pytest.raises(RuntimeError):
            with with_tx():
                meta_set("pg_inner_drop", "no")
                raise RuntimeError("inner fail")
    assert meta_get("pg_outer_keep") == "yes"
    assert meta_get("pg_inner_drop") is None

    # Unique partial index idx_conv_open_unique & writes.idempotency_key enforcement
    ndr = _sample_ndr("AWB-UNIQ-1", "NDR-UNIQ-1")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)
    c1 = create_conversation(id="c_uniq_1", awb="AWB-UNIQ-1", ndr=ndr, language="en", tms_key="k1")
    with pytest.raises(IntegrityError):
        create_conversation(id="c_uniq_2", awb="AWB-UNIQ-1", ndr=ndr, language="en", tms_key="k1")

    create_write(id="w1", conversation_id=c1["id"], awb="AWB-UNIQ-1", action="reattempt", payload={"slot": "morning"}, idempotency_key="idem-same-1")
    with pytest.raises(IntegrityError):
        create_write(id="w2", conversation_id=c1["id"], awb="AWB-UNIQ-1", action="reattempt", payload={"slot": "morning"}, idempotency_key="idem-same-1")

    # Webhook deduplication via idx_webhook_hash
    wh1 = log_webhook({"event": "ndr.created", "awb": "AWB-UNIQ-1", "seq": 1})
    wh2 = log_webhook({"event": "ndr.created", "awb": "AWB-UNIQ-1", "seq": 1})
    assert wh1["inserted"] is True
    assert wh2["inserted"] is False


def test_postgres_persistence_ordering_ledger_audit_and_reconnect(pg_test_db):
    ndr = _sample_ndr("AWB-PERSIST-1", "NDR-PERSIST-1")
    upsert_shipment_from_ndr(ndr)
    upsert_ndr(ndr)
    conv = create_conversation(
        id="c_persist_1",
        awb="AWB-PERSIST-1",
        ndr=ndr,
        language="en",
        tms_key="k-persist",
        source="api",
    )

    m1 = add_message(conversation_id=conv["id"], sender="agent", kind="outreach", text="Hello")
    m2 = add_message(conversation_id=conv["id"], sender="customer", kind="customer", text="Tomorrow morning")
    m3 = add_message(conversation_id=conv["id"], sender="agent", kind="reply", text="Scheduled!")

    create_write(
        id="w-persist-1",
        conversation_id=conv["id"],
        awb="AWB-PERSIST-1",
        action="reattempt",
        payload={"date": "2026-12-26", "slot": "morning"},
        idempotency_key="idem-persist-1",
    )
    update_write("idem-persist-1", {"status": "succeeded", "attempts": 1, "response": {"status": "REATTEMPT_SCHEDULED"}})
    add_timeline("AWB-PERSIST-1", conv["id"], "tms_write_succeeded", {"idempotencyKey": "idem-persist-1"})
    audit_pii(conversation_id=conv["id"], actor="ops-test", action="reveal")

    # Simulate engine disposal / process reconnect against PostgreSQL
    reset_db_handle()
    init_db(PG_TEST_URL)

    ship = get_shipment("AWB-PERSIST-1")
    assert ship is not None and ship["brand"] == "Wakefit"
    c_loaded = get_conversation(conv["id"])
    assert c_loaded is not None and c_loaded["awb"] == "AWB-PERSIST-1"

    msgs = list_messages(conv["id"])
    assert [m["id"] for m in msgs] == [m1["id"], m2["id"], m3["id"]]
    assert [m["text"] for m in msgs] == ["Hello", "Tomorrow morning", "Scheduled!"]

    wr = get_write("idem-persist-1")
    assert wr is not None and wr["status"] == "succeeded" and wr["attempts"] == 1
    tl = list_timeline("AWB-PERSIST-1")
    assert len(tl) == 1 and tl[0]["event"] == "tms_write_succeeded"

    with get_db().connect() as conn:
        audit_cnt = conn.execute(
            text("SELECT COUNT(*) FROM pii_audit WHERE conversation_id = :cid AND actor = 'ops-test'"),
            {"cid": conv["id"]},
        ).scalar()
        assert audit_cnt == 1


def test_postgres_multiprocess_concurrent_confirm(pg_test_db):
    def _run_py(snippet: str) -> str:
        env = dict(os.environ, DATABASE_URL=PG_TEST_URL)
        res = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True, check=True, env=env)
        return res.stdout.strip().splitlines()[-1]

    conv_id = _run_py(
        """
import asyncio
from backend.agent.agent import Agent
agent = Agent(client_factory=lambda _k: object())
async def go():
    s = await agent.start_conversation(awb='AWB-PG-MP', tms_key='k-pg-mp', source='eval', ndr={
        'ndr_id': 'NDR-PG-MP', 'awb': 'AWB-PG-MP', 'brand': 'Wakefit', 'reason_code': 'CUSTOMER_NOT_REACHABLE',
        'payment_mode': 'COD', 'cod_amount': 499,
        'customer': {'name': 'PG MP', 'phone': '9876543210', 'preferred_language': 'en'},
        'address': {'line1': '10 St', 'city': 'Pune', 'pincode': '411001'}, 'items': [{'name': 'Item', 'qty': 1}]
    })
    await agent.handle_customer_message(conversation_id=s['conversation']['id'], text='Deliver tomorrow morning please')
    print(s['conversation']['id'])
asyncio.run(go())
"""
    )

    child = f"""
import asyncio, json
from backend.agent.agent import Agent
posts = {{'n': 0}}
class SpyClient:
    async def reattempt(self, awb, payload, key):
        posts['n'] += 1
        await asyncio.sleep(0.08)
        return {{'awb': awb, 'status': 'REATTEMPT_SCHEDULED', 'next_attempt': payload}}
    async def get_shipment(self, awb):
        return {{'awb': awb, 'status': 'REATTEMPT_SCHEDULED'}}

agent = Agent(client_factory=lambda _k: SpyClient())
async def go():
    r = await agent.handle_customer_message(conversation_id={conv_id!r}, text='Yes, confirm')
    print(json.dumps({{'posts': posts['n'], 'replies': len(r['messages'])}}))
asyncio.run(go())
"""
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_py, child)
        f2 = pool.submit(_run_py, child)
        r1 = json.loads(f1.result())
        r2 = json.loads(f2.result())

    assert r1["posts"] + r2["posts"] == 1
    assert r1["replies"] + r2["replies"] == 1


def test_sqlite_to_postgres_full_data_parity():
    if not SQLITE_SOURCE_PATH.exists():
        pytest.skip("Original SQLite db/ndr.db not present")
    if not _pg_reachable(PG_MIGRATED_URL):
        pytest.skip("Migrated PostgreSQL dellivery_ndr database not reachable")

    sq = sqlite3.connect(f"file:{SQLITE_SOURCE_PATH.resolve()}?mode=ro", uri=True)
    sq.row_factory = sqlite3.Row
    pg_eng = create_engine(_sa_pg(PG_MIGRATED_URL), future=True)

    try:
        with pg_eng.connect() as pg:
            # 1. Non-destructive parity: every SQLite table count is <= live PostgreSQL count
            for tbl in sorted(EXPECTED_TABLES):
                sq_cnt = int(sq.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                pg_cnt = int(pg.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar() or 0)
                assert pg_cnt >= sq_cnt, f"Missing rows on {tbl}: sqlite={sq_cnt} vs postgres={pg_cnt}"

            # 2. Complete preservation of every migrated AWB and its core shipment fields
            sq_ships = {
                r["awb"]: (r["brand"], r["status"], r["payment_mode"], r["address_pincode"], r["opted_out"])
                for r in sq.execute("SELECT awb, brand, status, payment_mode, address_pincode, opted_out FROM shipments").fetchall()
            }
            pg_ships = {
                r[0]: (r[1], r[2], r[3], r[4], r[5])
                for r in pg.execute(
                    text("SELECT awb, brand, status, payment_mode, address_pincode, opted_out FROM shipments")
                ).fetchall()
            }
            for awb, vals in sq_ships.items():
                assert awb in pg_ships, f"Migrated AWB {awb} missing in PostgreSQL"
                assert pg_ships[awb] == vals, f"Shipment parity mismatch for {awb}"

            # 3. Sample 25 conversations (mix of earliest/latest eval & api) and verify full history parity
            sample_convs = sq.execute(
                """
                SELECT id, awb, source, status, outcome_action, outcome_json, language, created_at
                FROM conversations
                ORDER BY created_at ASC
                LIMIT 15
                """
            ).fetchall() + sq.execute(
                """
                SELECT id, awb, source, status, outcome_action, outcome_json, language, created_at
                FROM conversations
                ORDER BY created_at DESC
                LIMIT 10
                """
            ).fetchall()

            assert len(sample_convs) == 25
            for sc in sample_convs:
                cid = sc["id"]
                pc = pg.execute(
                    text(
                        "SELECT id, awb, source, status, outcome_action, outcome_json, language, created_at "
                        "FROM conversations WHERE id = :cid"
                    ),
                    {"cid": cid},
                ).fetchone()
                assert pc is not None, f"Missing conversation {cid} in PostgreSQL"
                assert tuple(pc) == (
                    sc["id"],
                    sc["awb"],
                    sc["source"],
                    sc["status"],
                    sc["outcome_action"],
                    sc["outcome_json"],
                    sc["language"],
                    sc["created_at"],
                )

                sq_msgs = [
                    (r["id"], r["sender"], r["kind"], r["text"], r["created_at"])
                    for r in sq.execute(
                        "SELECT id, sender, kind, text, created_at FROM messages WHERE conversation_id = ? ORDER BY created_at ASC, id ASC",
                        (cid,),
                    ).fetchall()
                ]
                pg_msgs = [
                    tuple(r)
                    for r in pg.execute(
                        text(
                            "SELECT id, sender, kind, text, created_at FROM messages "
                            "WHERE conversation_id = :cid ORDER BY created_at ASC, id ASC"
                        ),
                        {"cid": cid},
                    ).fetchall()
                ]
                assert sq_msgs == pg_msgs, f"Message history mismatch for {cid}"

            # 4. Meta key hash parity (never print secret values)
            sq_meta = {
                r["key"]: hashlib.sha256((r["value"] or "").encode()).hexdigest()
                for r in sq.execute("SELECT key, value FROM meta").fetchall()
            }
            pg_meta = {
                r[0]: hashlib.sha256((r[1] or "").encode()).hexdigest()
                for r in pg.execute(text("SELECT key, value FROM meta")).fetchall()
            }
            assert sq_meta == pg_meta
    finally:
        sq.close()
        pg_eng.dispose()

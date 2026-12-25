import concurrent.futures
import json
import sqlite3
import subprocess
import sys
from sqlalchemy import text

from backend.db import acquire_db_lock, get_db, init_db, meta_get, meta_set, reset_db_handle, with_tx


def _run_py_snippet(snippet: str) -> str:
    res = subprocess.run([sys.executable, "-c", snippet], capture_output=True, text=True, check=True)
    return res.stdout.strip().splitlines()[-1]


def test_multiprocess_begin_immediate_and_concurrent_confirm(tmp_path):
    db_file = str(tmp_path / "mp.db")
    reset_db_handle()
    init_db(db_file)

    with get_db().connect() as conn:
        assert conn.execute(text("PRAGMA busy_timeout")).fetchone()[0] == 5000
        assert conn.execute(text("PRAGMA journal_mode")).fetchone()[0].lower() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys")).fetchone()[0] == 1

    # Nested with_tx savepoint works cleanly
    with with_tx():
        with with_tx():
            meta_set("nested", "yes")
    assert meta_get("nested") == "yes"

    # Spawn two independent Python child processes confirming simultaneously
    conv_id = _run_py_snippet(
        f"""
import asyncio
from backend.agent.agent import Agent
agent = Agent(db_path={db_file!r}, client_factory=lambda _k: object())
async def go():
    s = await agent.start_conversation(awb='AWB-MP-PY', tms_key='k-mp', source='eval', ndr={{
        'ndr_id': 'NDR-MP-PY', 'awb': 'AWB-MP-PY', 'brand': 'Wakefit', 'reason_code': 'CUSTOMER_NOT_REACHABLE',
        'payment_mode': 'COD', 'cod_amount': 499,
        'customer': {{'name': 'MP User', 'phone': '9876543210', 'preferred_language': 'en'}},
        'address': {{'line1': '10 St', 'city': 'Pune', 'pincode': '411001'}}, 'items': [{{'name': 'Item', 'qty': 1}}]
    }})
    await agent.handle_customer_message(conversation_id=s['conversation']['id'], text='Deliver tomorrow morning please')
    print(s['conversation']['id'])
asyncio.run(go())
"""
    )

    child_code = f"""
import asyncio, json, time
from backend.agent.agent import Agent
posts = {{'n': 0}}
class SpyClient:
    async def reattempt(self, awb, payload, key):
        posts['n'] += 1
        await asyncio.sleep(0.06)
        return {{'awb': awb, 'status': 'REATTEMPT_SCHEDULED', 'next_attempt': payload}}
    async def get_shipment(self, awb):
        return {{'awb': awb, 'status': 'REATTEMPT_SCHEDULED'}}

agent = Agent(db_path={db_file!r}, client_factory=lambda _k: SpyClient())
async def go():
    r = await agent.handle_customer_message(conversation_id={conv_id!r}, text='Yes, correct')
    print(json.dumps({{'posts': posts['n'], 'replies': len(r['messages'])}}))
asyncio.run(go())
"""
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_py_snippet, child_code)
        f2 = pool.submit(_run_py_snippet, child_code)
        res1 = json.loads(f1.result())
        res2 = json.loads(f2.result())

    assert res1["posts"] + res2["posts"] == 1
    assert res1["replies"] + res2["replies"] == 1


def test_legacy_migration_and_expired_lease_recovery(tmp_path):
    legacy_db = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE shipments (awb TEXT PRIMARY KEY, brand TEXT NOT NULL, status TEXT NOT NULL, payment_mode TEXT, cod_amount INTEGER, address_line1 TEXT, address_landmark TEXT, address_city TEXT, address_pincode TEXT, customer_name TEXT, customer_phone TEXT, preferred_language TEXT, opted_out INTEGER NOT NULL DEFAULT 0, next_attempt_date TEXT, next_attempt_slot TEXT, raw TEXT NOT NULL, first_seen_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE ndr_events (ndr_id TEXT PRIMARY KEY, awb TEXT NOT NULL, reason_code TEXT NOT NULL, courier_remark TEXT, attempt_no INTEGER, attempted_at TEXT, raw TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE conversations (id TEXT PRIMARY KEY, awb TEXT NOT NULL, ndr_id TEXT, brand TEXT, reason_code TEXT, language TEXT NOT NULL DEFAULT 'en', status TEXT NOT NULL DEFAULT 'new', outcome_action TEXT, outcome_json TEXT, pending_json TEXT, tms_key TEXT, tms_key_hash TEXT, started_at TEXT, last_message_at TEXT, last_customer_message_at TEXT, resolved_at TEXT, reminder_sent_at TEXT, reminder_count INTEGER NOT NULL DEFAULT 0, takeover_by TEXT, takeover_at TEXT, llm_calls INTEGER NOT NULL DEFAULT 0, llm_prompt_tokens INTEGER NOT NULL DEFAULT 0, llm_completion_tokens INTEGER NOT NULL DEFAULT 0, llm_cost_paise REAL NOT NULL DEFAULT 0, messages_sent INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, sender TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, masked_text TEXT, meta TEXT, created_at TEXT NOT NULL);
        CREATE TABLE writes (id TEXT PRIMARY KEY, conversation_id TEXT, awb TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, response TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE timeline (id INTEGER PRIMARY KEY AUTOINCREMENT, awb TEXT NOT NULL, conversation_id TEXT, event TEXT NOT NULL, detail TEXT, source TEXT NOT NULL DEFAULT 'agent', at TEXT NOT NULL);
        CREATE TABLE brand_config (brand TEXT PRIMARY KEY, tone TEXT NOT NULL DEFAULT 'warm', allowed_actions TEXT NOT NULL DEFAULT '["reattempt","address_update","prepaid","rto","opt_out"]', languages TEXT NOT NULL DEFAULT '["en","hi","ta","hinglish"]', signature TEXT, updated_at TEXT NOT NULL);
        CREATE TABLE eval_runs (id TEXT PRIMARY KEY, mode TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'running', started_at TEXT NOT NULL, finished_at TEXT, total INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0, accuracy REAL, rescued INTEGER NOT NULL DEFAULT 0, cost_paise REAL NOT NULL DEFAULT 0, report TEXT);
        CREATE TABLE eval_results (run_id TEXT NOT NULL, conversation_id TEXT NOT NULL, reason_code TEXT, language TEXT, gold_action TEXT NOT NULL, predicted_action TEXT, correct INTEGER NOT NULL DEFAULT 0, detail TEXT, PRIMARY KEY (run_id, conversation_id));
        CREATE TABLE webhook_events (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
        CREATE TABLE db_locks (name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE pii_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT, actor TEXT, action TEXT, at TEXT NOT NULL);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO conversations (id, awb, brand, status, tms_key_hash, created_at, updated_at) VALUES ('c_old', 'AWB-OLD', 'Wakefit', 'resolved', 'h', '2026-12-21T00:00:00Z', '2026-12-21T00:00:00Z');
        """
    )
    conn.close()

    reset_db_handle()
    engine = init_db(legacy_db)
    with engine.connect() as conn:
        cols = [r[1] for r in conn.execute(text("PRAGMA table_info(conversations)")).fetchall()]
        assert "source" in cols
        assert conn.execute(text("SELECT status, source FROM conversations WHERE id = 'c_old'")).mappings().fetchone()["source"] == "api"
    assert acquire_db_lock("test:lock", "dead", ttl_ms=-5000) is True
    assert acquire_db_lock("test:lock", "new-owner", ttl_ms=5000) is True

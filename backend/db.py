"""SQLAlchemy 2.0 persistence layer supporting PostgreSQL (production) and SQLite (local/rollback)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import bindparam, create_engine, event, text as sql_text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.pool import NullPool

from backend.config import config
from backend.models import Base
from backend.time_utils import minutes_between, now_iso

_lock = threading.RLock()
_uid_lock = threading.Lock()
_last_uid_ns = 0
_local = threading.local()
_engine: Engine | None = None
_target_url: str | None = None


def key_hash(api_key: str | None) -> str:
    return hashlib.sha256(str(api_key or "").encode("utf-8")).hexdigest()[:32]


def tenant_scope(tms_key: str | None = None, *, tenant_key_hash: str | None = None) -> str:
    if tenant_key_hash:
        return str(tenant_key_hash)
    if tms_key:
        return key_hash(tms_key)
    return "default"


def uid(prefix: str = "") -> str:
    global _last_uid_ns
    with _uid_lock:
        ns = max(time.time_ns(), _last_uid_ns + 1)
        _last_uid_ns = ns
    return f"{prefix}{ns:016x}{secrets.token_hex(2)}"


def _safe_parse(value: Any, fallback: Any = None) -> Any:
    if value is None:
        return fallback
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except Exception:
        return fallback


def _to_sqlalchemy_url(raw: str | None) -> tuple[str, str | None]:
    target = (raw or config.db_url or "file:./db/ndr.db").strip()
    if target.startswith("postgresql://"):
        if "+psycopg" not in target:
            target = target.replace("postgresql://", "postgresql+psycopg://", 1)
        return target, None
    if target.startswith("postgres://"):
        target = target.replace("postgres://", "postgresql+psycopg://", 1)
        return target, None
    if target.startswith("postgresql+"):
        return target, None
    if target.startswith("sqlite:"):
        file_part = target.replace("sqlite:///", "", 1).replace("sqlite://", "", 1)
        return target, str(Path(file_part).resolve()) if file_part != ":memory:" else None
    file_path = target[5:] if target.startswith("file:") else target
    resolved = str(Path(file_path).resolve())
    return f"sqlite:///{resolved}", resolved


def _apply_sqlite_legacy_migrations(conn: Connection) -> None:
    """Keep compatibility with pre-Phase-8 SQLite snapshots before SQLAlchemy metadata verification."""
    existing_tables = {
        r[0]
        for r in conn.execute(sql_text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
    }
    if "webhook_events" in existing_tables:
        wh_cols = [r[1] for r in conn.execute(sql_text("PRAGMA table_info(webhook_events)")).fetchall()]
        if "event_hash" not in wh_cols:
            conn.execute(sql_text("ALTER TABLE webhook_events ADD COLUMN event_hash TEXT"))
    if "conversations" in existing_tables:
        conv_cols = [r[1] for r in conn.execute(sql_text("PRAGMA table_info(conversations)")).fetchall()]
        if "source" not in conv_cols:
            conn.execute(sql_text("ALTER TABLE conversations ADD COLUMN source TEXT NOT NULL DEFAULT 'api'"))
        if "schema_migrations" in existing_tables:
            applied_004 = conn.execute(
                sql_text("SELECT 1 FROM schema_migrations WHERE version = :v"), {"v": "004_conv_source"}
            ).fetchone()
            if not applied_004:
                conn.execute(sql_text("DROP INDEX IF EXISTS idx_conv_open_unique"))


def _record_migrations(conn: Connection) -> None:
    ts = now_iso()
    for ver in ("001_initial", "002_phase3_constraints", "003_db_locks", "004_conv_source", "005_python_backend", "006_postgresql_sqlalchemy", "007_tenant_isolation"):
        conn.execute(
            sql_text("INSERT INTO schema_migrations (version, applied_at) VALUES (:v, :at) ON CONFLICT(version) DO NOTHING"),
            {"v": ver, "at": ts},
        )


def init_db(db_target: str | None = None) -> Engine:
    global _engine, _target_url
    sa_url, sqlite_file = _to_sqlalchemy_url(db_target or config.db_url)
    with _lock:
        if _engine is not None and (_target_url == sa_url or db_target is None):
            return _engine
        if _engine is not None:
            try:
                _engine.dispose()
            except Exception:
                pass
            _engine = None

        if sqlite_file:
            Path(sqlite_file).parent.mkdir(parents=True, exist_ok=True)
            engine = create_engine(
                sa_url,
                future=True,
                poolclass=NullPool,
                connect_args={"timeout": 5.0, "check_same_thread": False},
            )

            @event.listens_for(engine, "connect")
            def _on_sqlite_connect(dbapi_conn, _record):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA busy_timeout = 5000")
                cur.execute("PRAGMA journal_mode = WAL")
                cur.execute("PRAGMA foreign_keys = ON")
                cur.close()
        else:
            engine = create_engine(
                sa_url,
                future=True,
                pool_pre_ping=True,
                pool_size=10,
                max_overflow=10,
            )

        with engine.begin() as conn:
            if engine.dialect.name == "sqlite":
                _apply_sqlite_legacy_migrations(conn)
            Base.metadata.create_all(conn)
            _record_migrations(conn)

        _engine = engine
        _target_url = sa_url
        return _engine


def reset_db_handle() -> None:
    global _engine, _target_url
    with _lock:
        if _engine is not None:
            try:
                _engine.dispose()
            except Exception:
                pass
        _engine = None
        _target_url = None


def get_engine() -> Engine:
    if _engine is None:
        return init_db(config.db_url)
    return _engine


def get_db() -> Engine:
    return get_engine()


def dialect_name() -> str:
    return get_engine().dialect.name


@contextlib.contextmanager
def _conn_ctx() -> Iterator[Connection]:
    existing: Connection | None = getattr(_local, "tx_conn", None)
    if existing is not None:
        yield existing
        return
    engine = get_engine()
    with engine.begin() as conn:
        yield conn


@contextlib.contextmanager
def with_tx() -> Iterator[Connection]:
    """Transactional block using BEGIN IMMEDIATE (SQLite) or BEGIN (PostgreSQL), plus SAVEPOINT on nesting."""
    engine = get_engine()
    depth = getattr(_local, "tx_depth", 0)
    if depth == 0:
        conn = engine.connect()
        try:
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.begin()
            _local.tx_conn = conn
            _local.tx_depth = 1
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                _local.tx_depth = 0
                _local.tx_conn = None
        finally:
            conn.close()
    else:
        conn = getattr(_local, "tx_conn")
        assert conn is not None
        _local.tx_depth = depth + 1
        try:
            with conn.begin_nested():
                yield conn
        finally:
            _local.tx_depth = depth


def _mapping_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Distributed DB locks, reminders & meta
# ---------------------------------------------------------------------------


def acquire_db_lock(name: str, owner: str, ttl_ms: int = 15000) -> bool:
    now_dt = datetime.now(timezone.utc)
    now_s = now_iso(now_dt)
    expires_s = now_iso(now_dt + timedelta(milliseconds=ttl_ms))
    with _conn_ctx() as conn:
        res = conn.execute(
            sql_text(
                """
                INSERT INTO db_locks (name, owner, expires_at) VALUES (:name, :owner, :exp)
                ON CONFLICT(name) DO UPDATE SET owner = EXCLUDED.owner, expires_at = EXCLUDED.expires_at
                WHERE db_locks.expires_at <= :now OR db_locks.owner = EXCLUDED.owner
                """
            ),
            {"name": name, "owner": owner, "exp": expires_s, "now": now_s},
        )
        return (res.rowcount or 0) > 0


def release_db_lock(name: str, owner: str) -> None:
    with _conn_ctx() as conn:
        conn.execute(sql_text("DELETE FROM db_locks WHERE name = :n AND owner = :o"), {"n": name, "o": owner})


def claim_reminder(conversation_id: str, now_s: str | None = None) -> bool:
    ts = now_s or now_iso()
    with _conn_ctx() as conn:
        res = conn.execute(
            sql_text(
                """
                UPDATE conversations
                SET reminder_count = 1, reminder_sent_at = :ts, updated_at = :ts
                WHERE id = :cid AND reminder_count = 0 AND last_customer_message_at IS NULL
                  AND status IN ('outreach','awaiting','needs_input','pending_confirm')
                """
            ),
            {"ts": ts, "cid": conversation_id},
        )
        return (res.rowcount or 0) > 0


def meta_get(key: str) -> str | None:
    with _conn_ctx() as conn:
        row = conn.execute(sql_text("SELECT value FROM meta WHERE key = :k"), {"k": key}).mappings().fetchone()
        return row["value"] if row else None


def meta_set(key: str, value: str) -> None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text("INSERT INTO meta(key, value) VALUES(:k, :v) ON CONFLICT(key) DO UPDATE SET value = EXCLUDED.value"),
            {"k": key, "v": value},
        )


# ---------------------------------------------------------------------------
# Shipments and NDR events
# ---------------------------------------------------------------------------


def upsert_shipment_from_ndr(ndr: dict[str, Any], *, tenant_key_hash: str | None = None) -> None:
    awb = ndr.get("awb")
    if not awb:
        return
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    # Guard against out-of-order stale webhooks overwriting newer shipment state/attempts within this tenant
    existing = get_shipment(awb, tenant_key_hash=tkh)
    if existing:
        if existing.get("status") not in (None, "", "NDR"):
            return
        latest = get_latest_ndr_for_awb(awb, tenant_key_hash=tkh)
        inc_at = str(ndr.get("attempted_at") or "")
        cur_at = str((latest or {}).get("attempted_at") or "")
        if inc_at and cur_at and inc_at < cur_at:
            return

    now_s = now_iso()
    addr = ndr.get("address") if isinstance(ndr.get("address"), dict) else {}
    cust = ndr.get("customer") if isinstance(ndr.get("customer"), dict) else {}
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                """
                INSERT INTO shipments (tenant_key_hash, awb, brand, status, payment_mode, cod_amount, address_line1, address_landmark,
                   address_city, address_pincode, customer_name, customer_phone, preferred_language, opted_out,
                   next_attempt_date, next_attempt_slot, raw, first_seen_at, updated_at)
                VALUES (:tkh, :awb, :brand, 'NDR', :pm, :cod, :l1, :lm, :city, :pin, :cname, :cphone, :plang, :opted_out, NULL, NULL, :raw, :now_s, :now_s)
                ON CONFLICT(tenant_key_hash, awb) DO UPDATE SET
                   brand = EXCLUDED.brand,
                   status = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.status ELSE shipments.status END,
                   payment_mode = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.payment_mode ELSE shipments.payment_mode END,
                   cod_amount = EXCLUDED.cod_amount,
                   address_line1 = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.address_line1 ELSE shipments.address_line1 END,
                   address_landmark = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.address_landmark ELSE shipments.address_landmark END,
                   address_city = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.address_city ELSE shipments.address_city END,
                   address_pincode = CASE WHEN shipments.status = 'NDR' THEN EXCLUDED.address_pincode ELSE shipments.address_pincode END,
                   customer_name = EXCLUDED.customer_name,
                   customer_phone = EXCLUDED.customer_phone,
                   preferred_language = EXCLUDED.preferred_language,
                   opted_out = CASE WHEN shipments.opted_out = 1 THEN 1 ELSE EXCLUDED.opted_out END,
                   raw = EXCLUDED.raw,
                   updated_at = EXCLUDED.updated_at
                """
            ),
            {
                "tkh": tkh,
                "awb": ndr.get("awb"),
                "brand": ndr.get("brand") or "Dellivery",
                "pm": ndr.get("payment_mode"),
                "cod": ndr.get("cod_amount"),
                "l1": addr.get("line1"),
                "lm": addr.get("landmark"),
                "city": addr.get("city"),
                "pin": addr.get("pincode"),
                "cname": cust.get("name"),
                "cphone": cust.get("phone"),
                "plang": cust.get("preferred_language"),
                "opted_out": 1 if ndr.get("opted_out") else 0,
                "raw": json.dumps(ndr),
                "now_s": now_s,
            },
        )


def apply_shipment_snapshot(snap: dict[str, Any] | None, *, tenant_key_hash: str | None = None) -> None:
    if not isinstance(snap, dict) or not snap.get("awb"):
        return
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    addr = snap.get("address") if isinstance(snap.get("address"), dict) else {}
    nxt = snap.get("next_attempt") if isinstance(snap.get("next_attempt"), dict) else {}
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                """
                UPDATE shipments SET status=:st, payment_mode=:pm, cod_amount=:cod, address_line1=:l1, address_landmark=:lm,
                   address_city=:city, address_pincode=:pin, opted_out=:oo, next_attempt_date=:nd, next_attempt_slot=:ns,
                   raw=:raw, updated_at=:ts
                WHERE tenant_key_hash=:tkh AND awb=:awb
                """
            ),
            {
                "tkh": tkh,
                "st": snap.get("status"),
                "pm": snap.get("payment_mode"),
                "cod": snap.get("cod_amount"),
                "l1": addr.get("line1"),
                "lm": addr.get("landmark"),
                "city": addr.get("city"),
                "pin": addr.get("pincode"),
                "oo": 1 if snap.get("opted_out") else 0,
                "nd": nxt.get("date"),
                "ns": nxt.get("slot"),
                "raw": json.dumps(snap),
                "ts": now_iso(),
                "awb": snap.get("awb"),
            },
        )


def mark_shipment_opted_out(awb: str, now_s: str | None = None, *, tenant_key_hash: str | None = None) -> None:
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    with _conn_ctx() as conn:
        conn.execute(
            sql_text("UPDATE shipments SET opted_out = 1, updated_at = :ts WHERE tenant_key_hash = :tkh AND awb = :awb"),
            {"ts": now_s or now_iso(), "tkh": tkh, "awb": awb},
        )


def upsert_ndr(ndr: dict[str, Any], *, tenant_key_hash: str | None = None) -> bool:
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    nid = ndr.get("ndr_id")
    if not nid:
        sig = f"{ndr.get('awb') or ''}:{ndr.get('reason_code') or ''}:{ndr.get('attempted_at') or ''}"
        nid = "ndr_" + hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]
    with _conn_ctx() as conn:
        res = conn.execute(
            sql_text(
                """
                INSERT INTO ndr_events (tenant_key_hash, ndr_id, awb, reason_code, courier_remark, attempt_no, attempted_at, raw, created_at)
                VALUES (:tkh, :nid, :awb, :rc, :cr, :ano, :aat, :raw, :now_s)
                ON CONFLICT(tenant_key_hash, ndr_id) DO UPDATE SET raw = EXCLUDED.raw, reason_code = EXCLUDED.reason_code
                """
            ),
            {
                "tkh": tkh,
                "nid": nid,
                "awb": ndr.get("awb"),
                "rc": ndr.get("reason_code") or "UNKNOWN",
                "cr": ndr.get("courier_remark"),
                "ano": ndr.get("attempt_no"),
                "aat": ndr.get("attempted_at"),
                "raw": json.dumps(ndr),
                "now_s": now_iso(),
            },
        )
        return (res.rowcount or 0) > 0


def get_shipment(awb: str, *, tenant_key_hash: str | None = None) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            row = conn.execute(
                sql_text("SELECT * FROM shipments WHERE tenant_key_hash = :tkh AND awb = :a"),
                {"tkh": tenant_key_hash, "a": awb},
            ).mappings().fetchone()
        else:
            row = conn.execute(
                sql_text(
                    "SELECT * FROM shipments WHERE awb = :a ORDER BY CASE WHEN tenant_key_hash = 'default' THEN 0 ELSE 1 END, updated_at DESC LIMIT 1"
                ),
                {"a": awb},
            ).mappings().fetchone()
        return _mapping_dict(row)


def get_ndr(ndr_id: str, *, tenant_key_hash: str | None = None) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            row = conn.execute(
                sql_text("SELECT * FROM ndr_events WHERE tenant_key_hash = :tkh AND ndr_id = :id"),
                {"tkh": tenant_key_hash, "id": ndr_id},
            ).mappings().fetchone()
        else:
            row = conn.execute(
                sql_text(
                    "SELECT * FROM ndr_events WHERE ndr_id = :id ORDER BY CASE WHEN tenant_key_hash = 'default' THEN 0 ELSE 1 END LIMIT 1"
                ),
                {"id": ndr_id},
            ).mappings().fetchone()
        return _mapping_dict(row)


def get_latest_ndr_for_awb(awb: str, *, tenant_key_hash: str | None = None) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            row = conn.execute(
                sql_text("SELECT * FROM ndr_events WHERE tenant_key_hash = :tkh AND awb = :a ORDER BY attempted_at DESC LIMIT 1"),
                {"tkh": tenant_key_hash, "a": awb},
            ).mappings().fetchone()
        else:
            row = conn.execute(
                sql_text("SELECT * FROM ndr_events WHERE awb = :a ORDER BY attempted_at DESC LIMIT 1"),
                {"a": awb},
            ).mappings().fetchone()
        return _mapping_dict(row)


def list_ndrs_by_awb(awb: str, *, tenant_key_hash: str | None = None) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            rows = conn.execute(
                sql_text("SELECT * FROM ndr_events WHERE tenant_key_hash = :tkh AND awb = :a ORDER BY attempt_no ASC, attempted_at ASC"),
                {"tkh": tenant_key_hash, "a": awb},
            ).mappings().fetchall()
        else:
            rows = conn.execute(
                sql_text("SELECT * FROM ndr_events WHERE awb = :a ORDER BY attempt_no ASC, attempted_at ASC"),
                {"a": awb},
            ).mappings().fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Conversations & messages
# ---------------------------------------------------------------------------


def _hydrate_conversation(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    d["outcome_json"] = _safe_parse(d.get("outcome_json"), None)
    d["pending_json"] = _safe_parse(d.get("pending_json"), None)
    return d


def create_conversation(
    *,
    id: str,
    awb: str,
    ndr: dict[str, Any] | None,
    language: str,
    tms_key: str | None,
    tenant_key_hash: str | None = None,
    source: str = "api",
    now: str | None = None,
) -> dict[str, Any] | None:
    ts = now or now_iso()
    scope_hash = tenant_scope(tenant_key_hash=tenant_key_hash)
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                """
                INSERT INTO conversations (id, tenant_key_hash, awb, ndr_id, brand, reason_code, language, status, tms_key, tms_key_hash, source, created_at, updated_at)
                VALUES (:id, :tenant_kh, :awb, :nid, :brand, :rc, :lang, 'new', :tk, :tkh, :src, :ts, :ts)
                """
            ),
            {
                "id": id,
                "tenant_kh": scope_hash,
                "awb": awb,
                "nid": ndr.get("ndr_id") if ndr else None,
                "brand": ndr.get("brand") if ndr else None,
                "rc": ndr.get("reason_code") if ndr else None,
                "lang": language,
                "tk": tms_key or None,
                "tkh": key_hash(tms_key) if tms_key else None,
                "src": source or "api",
                "ts": ts,
            },
        )
    return get_conversation(id)


def get_conversation(id: str) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        row = conn.execute(sql_text("SELECT * FROM conversations WHERE id = :id"), {"id": id}).mappings().fetchone()
        return _hydrate_conversation(row)


def find_open_conversation(awb: str, tms_key_hash: str, source: str = "api") -> dict[str, Any] | None:
    clause = "COALESCE(source, 'api') = 'eval'" if source == "eval" else "COALESCE(source, 'api') != 'eval'"
    with _conn_ctx() as conn:
        row = conn.execute(
            sql_text(
                f"SELECT * FROM conversations WHERE awb = :a AND tms_key_hash = :h AND {clause} "
                "AND status IN ('new','outreach','awaiting','needs_input','pending_confirm') ORDER BY created_at DESC LIMIT 1"
            ),
            {"a": awb, "h": tms_key_hash},
        ).mappings().fetchone()
        return _hydrate_conversation(row)


def _conversation_filter_clause(
    *,
    alias: str = "",
    status: str | None = None,
    reason: str | None = None,
    brand: str | None = None,
    allowed_brands: list[str] | None = None,
    language: str | None = None,
    outcome: str | None = None,
    date: str | None = None,
    q: str | None = None,
) -> tuple[list[str], dict[str, Any], list[Any]]:
    p = f"{alias}." if alias else ""
    id_col = f"{p}id"
    where = [f"{p}awb NOT LIKE 'EVAL-%'", f"COALESCE({p}source, 'api') != 'eval'"]
    params: dict[str, Any] = {}
    exp_binds: list[Any] = []

    if allowed_brands:
        where.append(f"LOWER({p}brand) IN :allowed_brands")
        params["allowed_brands"] = [b.lower() for b in allowed_brands]
        exp_binds.append(bindparam("allowed_brands", expanding=True))
    if status:
        statuses = [s for s in str(status).split(",") if s]
        if statuses:
            where.append(f"{p}status IN :statuses")
            params["statuses"] = statuses
            exp_binds.append(bindparam("statuses", expanding=True))
    if reason:
        where.append(f"{p}reason_code = :reason")
        params["reason"] = reason
    if brand:
        where.append(f"{p}brand = :brand")
        params["brand"] = brand
    if language:
        where.append(f"{p}language = :language")
        params["language"] = language
    if outcome:
        where.append(f"{p}outcome_action = :outcome")
        params["outcome"] = outcome
    if date:
        where.append(f"substr(COALESCE({p}started_at, {p}created_at), 1, 10) = :date_ymd")
        params["date_ymd"] = date
    if q:
        where.append(
            f"({p}awb LIKE :q OR {id_col} LIKE :q OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = {id_col} AND m.text LIKE :q))"
        )
        params["q"] = f"%{q}%"
    return where, params, exp_binds


def list_conversations(
    *,
    status: str | None = None,
    reason: str | None = None,
    brand: str | None = None,
    allowed_brands: list[str] | None = None,
    language: str | None = None,
    outcome: str | None = None,
    date: str | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    where, params, binds = _conversation_filter_clause(
        alias="c",
        status=status,
        reason=reason,
        brand=brand,
        allowed_brands=allowed_brands,
        language=language,
        outcome=outcome,
        date=date,
        q=q,
    )
    sql = (
        f"SELECT c.*, s.customer_name, s.customer_phone FROM conversations c "
        f"LEFT JOIN shipments s ON s.awb = c.awb AND s.tenant_key_hash = c.tenant_key_hash WHERE {' AND '.join(where)} "
        f"ORDER BY COALESCE(c.last_message_at, c.created_at) DESC LIMIT :lim OFFSET :off"
    )
    stmt = sql_text(sql)
    if binds:
        stmt = stmt.bindparams(*binds)
    params["lim"] = limit
    params["off"] = offset
    with _conn_ctx() as conn:
        rows = conn.execute(stmt, params).mappings().fetchall()
        return [_hydrate_conversation(r) for r in rows if r is not None]


def count_conversations(
    *,
    status: str | None = None,
    reason: str | None = None,
    brand: str | None = None,
    allowed_brands: list[str] | None = None,
    language: str | None = None,
    outcome: str | None = None,
    date: str | None = None,
    q: str | None = None,
) -> int:
    where, params, binds = _conversation_filter_clause(
        alias="",
        status=status,
        reason=reason,
        brand=brand,
        allowed_brands=allowed_brands,
        language=language,
        outcome=outcome,
        date=date,
        q=q,
    )
    stmt = sql_text(f"SELECT COUNT(*) AS n FROM conversations WHERE {' AND '.join(where)}")
    if binds:
        stmt = stmt.bindparams(*binds)
    with _conn_ctx() as conn:
        row = conn.execute(stmt, params).mappings().fetchone()
        return int(row["n"]) if row else 0


_ALLOWED_CONV_PATCH = {
    "status", "language", "outcome_action", "outcome_json", "pending_json", "started_at",
    "last_message_at", "last_customer_message_at", "resolved_at", "reminder_sent_at",
    "reminder_count", "takeover_by", "takeover_at", "llm_calls", "llm_prompt_tokens",
    "llm_completion_tokens", "llm_cost_paise", "messages_sent", "ndr_id", "reason_code", "brand",
}


def update_conversation(id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    sets: list[str] = []
    params: dict[str, Any] = {"id": id, "updated_at": now_iso()}
    for k, v in patch.items():
        if k not in _ALLOWED_CONV_PATCH:
            continue
        sets.append(f"{k} = :{k}")
        params[k] = v
    if not sets:
        return get_conversation(id)
    sets.append("updated_at = :updated_at")
    with _conn_ctx() as conn:
        conn.execute(sql_text(f"UPDATE conversations SET {', '.join(sets)} WHERE id = :id"), params)
    return get_conversation(id)


def add_message(
    *,
    conversation_id: str,
    sender: str,
    kind: str,
    text: str,
    masked_text: str | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mid = uid("m_")
    ts = now_iso()
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                "INSERT INTO messages (id, conversation_id, sender, kind, text, masked_text, meta, created_at) "
                "VALUES (:id, :cid, :sender, :kind, :txt, :mtxt, :meta, :ts)"
            ),
            {
                "id": mid,
                "cid": conversation_id,
                "sender": sender,
                "kind": kind,
                "txt": text,
                "mtxt": masked_text,
                "meta": json.dumps(meta) if meta is not None else None,
                "ts": ts,
            },
        )
    return {"id": mid, "conversation_id": conversation_id, "sender": sender, "kind": kind, "text": text, "created_at": ts}


def list_messages(conversation_id: str) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        rows = conn.execute(
            sql_text("SELECT * FROM messages WHERE conversation_id = :cid ORDER BY created_at ASC, id ASC"),
            {"cid": conversation_id},
        ).mappings().fetchall()
        return [dict(r) for r in rows]


def get_last_messages(conversation_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not conversation_ids:
        return {}
    stmt = sql_text(
        """
        SELECT m.* FROM messages m
        JOIN (SELECT conversation_id, MAX(created_at) AS mc FROM messages WHERE conversation_id IN :cids GROUP BY conversation_id) x
          ON m.conversation_id = x.conversation_id AND m.created_at = x.mc
        """
    ).bindparams(bindparam("cids", expanding=True))
    with _conn_ctx() as conn:
        rows = conn.execute(stmt, {"cids": conversation_ids}).mappings().fetchall()
        return {r["conversation_id"]: dict(r) for r in rows}


# ---------------------------------------------------------------------------
# Idempotent write ledger & timeline
# ---------------------------------------------------------------------------


def create_write(
    *,
    id: str,
    conversation_id: str | None,
    awb: str,
    action: str,
    payload: dict[str, Any],
    idempotency_key: str,
    tenant_key_hash: str | None = None,
    now: str | None = None,
) -> dict[str, Any] | None:
    ts = now or now_iso()
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                """
                INSERT INTO writes (id, tenant_key_hash, conversation_id, awb, action, payload, idempotency_key, status, attempts, created_at, updated_at)
                VALUES (:id, :tkh, :cid, :awb, :act, :pl, :ik, 'pending', 0, :ts, :ts)
                """
            ),
            {"id": id, "tkh": tkh, "cid": conversation_id, "awb": awb, "act": action, "pl": json.dumps(payload), "ik": idempotency_key, "ts": ts},
        )
    return get_write(idempotency_key)


def get_write(idempotency_key: str) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        return _mapping_dict(conn.execute(sql_text("SELECT * FROM writes WHERE idempotency_key = :ik"), {"ik": idempotency_key}).mappings().fetchone())


def update_write(idempotency_key: str, patch: dict[str, Any]) -> None:
    sets: list[str] = []
    params: dict[str, Any] = {"ik": idempotency_key, "updated_at": now_iso()}
    for k, v in patch.items():
        if k not in {"status", "attempts", "last_error", "response"}:
            continue
        sets.append(f"{k} = :{k}")
        params[k] = json.dumps(v) if isinstance(v, (dict, list)) else v
    if not sets:
        return
    sets.append("updated_at = :updated_at")
    with _conn_ctx() as conn:
        conn.execute(sql_text(f"UPDATE writes SET {', '.join(sets)} WHERE idempotency_key = :ik"), params)


def list_writes(awb: str, *, tenant_key_hash: str | None = None) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            rows = conn.execute(
                sql_text("SELECT * FROM writes WHERE tenant_key_hash = :tkh AND awb = :a ORDER BY created_at ASC"),
                {"tkh": tenant_key_hash, "a": awb},
            ).mappings().fetchall()
        else:
            rows = conn.execute(sql_text("SELECT * FROM writes WHERE awb = :a ORDER BY created_at ASC"), {"a": awb}).mappings().fetchall()
        return [dict(r) for r in rows]


def list_recoverable_writes(*, stale_ms: int = 30000, limit: int = 50) -> list[dict[str, Any]]:
    cutoff = now_iso(datetime.now(timezone.utc) - timedelta(milliseconds=max(0, stale_ms)))
    with _conn_ctx() as conn:
        rows = conn.execute(
            sql_text(
                "SELECT * FROM writes WHERE status = 'unknown' OR (status = 'pending' AND updated_at <= :cut) "
                "ORDER BY updated_at ASC LIMIT :lim"
            ),
            {"cut": cutoff, "lim": limit},
        ).mappings().fetchall()
        return [dict(r) for r in rows]


def add_timeline(
    awb: str,
    conversation_id: str | None,
    event_name: str,
    detail: Any = None,
    source: str = "agent",
    at: str | None = None,
    *,
    tenant_key_hash: str | None = None,
) -> None:
    detail_str = None if detail is None else (detail if isinstance(detail, str) else json.dumps(detail))
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash)
    with _conn_ctx() as conn:
        conn.execute(
            sql_text("INSERT INTO timeline (tenant_key_hash, awb, conversation_id, event, detail, source, at) VALUES (:tkh, :a, :c, :e, :d, :s, :at)"),
            {"tkh": tkh, "a": awb, "c": conversation_id, "e": event_name, "d": detail_str, "s": source, "at": at or now_iso()},
        )


def list_timeline(awb: str, limit: int = 200, *, tenant_key_hash: str | None = None) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        if tenant_key_hash is not None:
            rows = conn.execute(
                sql_text("SELECT * FROM timeline WHERE tenant_key_hash = :tkh AND awb = :a ORDER BY at ASC, id ASC LIMIT :lim"),
                {"tkh": tenant_key_hash, "a": awb, "lim": limit},
            ).mappings().fetchall()
        else:
            rows = conn.execute(
                sql_text("SELECT * FROM timeline WHERE awb = :a ORDER BY at ASC, id ASC LIMIT :lim"), {"a": awb, "lim": limit}
            ).mappings().fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Brand configuration
# ---------------------------------------------------------------------------


def _hydrate_brand(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["allowed_actions"] = _safe_parse(d.get("allowed_actions"), [])
    d["languages"] = _safe_parse(d.get("languages"), [])
    return d


def get_brand_config(brand: str | None) -> dict[str, Any] | None:
    if not brand:
        return None
    with _conn_ctx() as conn:
        row = conn.execute(sql_text("SELECT * FROM brand_config WHERE brand = :b"), {"b": brand}).mappings().fetchone()
        return _hydrate_brand(row) if row else None


def list_brand_configs() -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        return [_hydrate_brand(r) for r in conn.execute(sql_text("SELECT * FROM brand_config ORDER BY brand ASC")).mappings().fetchall()]


def set_brand_config(
    brand: str,
    *,
    tone: str | None = None,
    allowed_actions: list[str] | None = None,
    languages: list[str] | None = None,
    signature: str | None = None,
) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                """
                INSERT INTO brand_config (brand, tone, allowed_actions, languages, signature, updated_at)
                VALUES (:b, :t, :aa, :lg, :sig, :ts)
                ON CONFLICT(brand) DO UPDATE SET tone=EXCLUDED.tone, allowed_actions=EXCLUDED.allowed_actions,
                  languages=EXCLUDED.languages, signature=EXCLUDED.signature, updated_at=EXCLUDED.updated_at
                """
            ),
            {
                "b": brand,
                "t": tone or "warm",
                "aa": json.dumps(allowed_actions or ["reattempt", "address_update", "prepaid", "rto", "opt_out"]),
                "lg": json.dumps(languages or ["en", "hi", "ta", "hinglish"]),
                "sig": signature,
                "ts": now_iso(),
            },
        )
    return get_brand_config(brand)


def brand_config_for(brand: str | None) -> dict[str, Any]:
    row = get_brand_config(brand)
    if row:
        return row
    return {
        "brand": brand,
        "tone": "warm",
        "allowed_actions": ["reattempt", "address_update", "prepaid", "rto", "opt_out"],
        "languages": ["en", "hi", "ta", "hinglish"],
        "signature": None,
    }


def list_distinct_live_brands() -> list[str]:
    with _conn_ctx() as conn:
        rows = conn.execute(
            sql_text("SELECT DISTINCT brand FROM conversations WHERE brand IS NOT NULL AND awb NOT LIKE 'EVAL-%' AND COALESCE(source, 'api') != 'eval' ORDER BY brand ASC")
        ).mappings().fetchall()
        return [r["brand"] for r in rows]


# ---------------------------------------------------------------------------
# Metrics, Eval Runs & Audit / Webhook logs
# ---------------------------------------------------------------------------


def compute_metrics(*, allowed_brands: list[str] | None = None) -> dict[str, Any]:
    params: dict[str, Any] = {}
    binds: list[Any] = []
    brand_sql = ""
    if allowed_brands:
        brand_sql = " AND LOWER(brand) IN :allowed_brands"
        params["allowed_brands"] = [b.lower() for b in allowed_brands]
        binds.append(bindparam("allowed_brands", expanding=True))
    base_where = f"awb NOT LIKE 'EVAL-%' AND COALESCE(source, 'api') != 'eval'{brand_sql}"

    def _run(sql: str):
        stmt = sql_text(sql)
        if binds:
            stmt = stmt.bindparams(*binds)
        return stmt

    with _conn_ctx() as conn:
        row = dict(
            conn.execute(
                _run(
                    f"""
                    SELECT
                      COUNT(*) AS total,
                      SUM(CASE WHEN messages_sent > 0 THEN 1 ELSE 0 END) AS contacted,
                      SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END) AS resolved,
                      SUM(CASE WHEN outcome_action IN ('reattempt','address_update','prepaid') THEN 1 ELSE 0 END) AS rescued,
                      SUM(CASE WHEN status IN ('handoff','needs_input','pending_confirm') THEN 1 ELSE 0 END) AS open,
                      SUM(CASE WHEN outcome_action = 'rto' THEN 1 ELSE 0 END) AS rto,
                      SUM(CASE WHEN outcome_action = 'opt_out' THEN 1 ELSE 0 END) AS opted_out,
                      SUM(CASE WHEN outcome_action = 'close_politely' THEN 1 ELSE 0 END) AS closed_abuse,
                      SUM(llm_cost_paise) AS cost_paise,
                      SUM(llm_calls) AS llm_calls,
                      SUM(llm_prompt_tokens + llm_completion_tokens) AS llm_tokens
                    FROM conversations WHERE {base_where}
                    """
                ),
                params,
            ).mappings().fetchone()
        )

        ts_rows = conn.execute(
            _run(f"SELECT resolved_at, started_at FROM conversations WHERE {base_where} AND status='resolved' AND resolved_at IS NOT NULL AND started_at IS NOT NULL"),
            params,
        ).mappings().fetchall()
        resolved_times: list[float] = []
        for tr in ts_rows:
            try:
                resolved_times.append(minutes_between(tr["started_at"], tr["resolved_at"]))
            except Exception:
                pass

        by_reason = [dict(r) for r in conn.execute(_run(f"SELECT reason_code, COUNT(*) AS n FROM conversations WHERE {base_where} GROUP BY reason_code ORDER BY n DESC"), params).mappings().fetchall()]
        by_language = [dict(r) for r in conn.execute(_run(f"SELECT language, COUNT(*) AS n FROM conversations WHERE {base_where} GROUP BY language ORDER BY n DESC"), params).mappings().fetchall()]
        by_status = [dict(r) for r in conn.execute(_run(f"SELECT status, COUNT(*) AS n FROM conversations WHERE {base_where} GROUP BY status ORDER BY n DESC"), params).mappings().fetchall()]
        outcomes = [dict(r) for r in conn.execute(_run(f"SELECT outcome_action, COUNT(*) AS n FROM conversations WHERE {base_where} AND outcome_action IS NOT NULL GROUP BY outcome_action ORDER BY n DESC"), params).mappings().fetchall()]

    return {
        "total": row["total"] or 0,
        "contacted": row["contacted"] or 0,
        "resolved": row["resolved"] or 0,
        "rescued": row["rescued"] or 0,
        "open": row["open"] or 0,
        "rto": row["rto"] or 0,
        "opted_out": row["opted_out"] or 0,
        "closed_abuse": row["closed_abuse"] or 0,
        "cost_paise": row["cost_paise"] or 0,
        "llm_calls": row["llm_calls"] or 0,
        "llm_tokens": row["llm_tokens"] or 0,
        "resolve_minutes": resolved_times,
        "by_reason": by_reason,
        "by_language": by_language,
        "by_status": by_status,
        "outcomes": outcomes,
    }


def create_eval_run(*, id: str, mode: str, now: str | None = None) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text("INSERT INTO eval_runs (id, mode, status, started_at) VALUES (:id, :mode, 'running', :ts)"),
            {"id": id, "mode": mode, "ts": now or now_iso()},
        )
    return get_eval_run(id)


def finish_eval_run(id: str, *, total: int, correct: int, accuracy: float, rescued: int, cost_paise: float, report: Any) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                "UPDATE eval_runs SET status='finished', finished_at=:fa, total=:tot, correct=:cor, accuracy=:acc, "
                "rescued=:res, cost_paise=:cp, report=:rep WHERE id=:id"
            ),
            {"fa": now_iso(), "tot": total, "cor": correct, "acc": accuracy, "res": rescued, "cp": cost_paise, "rep": json.dumps(report), "id": id},
        )
    return get_eval_run(id)


def get_eval_run(id: str) -> dict[str, Any] | None:
    with _conn_ctx() as conn:
        row = conn.execute(sql_text("SELECT * FROM eval_runs WHERE id = :id"), {"id": id}).mappings().fetchone()
        if not row:
            return None
        d = dict(row)
        d["report"] = _safe_parse(d.get("report"), None)
        return d


def list_eval_runs(limit: int = 20) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        rows = conn.execute(sql_text("SELECT * FROM eval_runs ORDER BY started_at DESC LIMIT :lim"), {"lim": limit}).mappings().fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["report"] = _safe_parse(d.get("report"), None)
            out.append(d)
        return out


def add_eval_result(
    *,
    run_id: str,
    conversation_id: str,
    reason_code: str | None,
    language: str | None,
    gold_action: str,
    predicted_action: str | None,
    correct: bool,
    detail: Any,
) -> None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text(
                "INSERT INTO eval_results (run_id, conversation_id, reason_code, language, gold_action, predicted_action, correct, detail) "
                "VALUES (:rid, :cid, :rc, :lg, :ga, :pa, :cor, :det)"
            ),
            {
                "rid": run_id,
                "cid": conversation_id,
                "rc": reason_code,
                "lg": language,
                "ga": gold_action,
                "pa": predicted_action,
                "cor": 1 if correct else 0,
                "det": json.dumps(detail) if detail is not None else None,
            },
        )


def list_eval_results(run_id: str) -> list[dict[str, Any]]:
    with _conn_ctx() as conn:
        rows = conn.execute(sql_text("SELECT * FROM eval_results WHERE run_id = :rid"), {"rid": run_id}).mappings().fetchall()
        return [dict(r) for r in rows]


def log_webhook(payload: Any) -> dict[str, Any]:
    serialized = json.dumps(payload if payload is not None else {})
    ev_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:32]
    with _conn_ctx() as conn:
        res = conn.execute(
            sql_text(
                "INSERT INTO webhook_events (event_hash, payload, created_at) VALUES (:h, :p, :ts) "
                "ON CONFLICT(event_hash) WHERE event_hash IS NOT NULL DO NOTHING"
            ),
            {"h": ev_hash, "p": serialized, "ts": now_iso()},
        )
        return {"inserted": (res.rowcount or 0) > 0, "eventHash": ev_hash}


def audit_pii(*, conversation_id: str | None, actor: str | None, action: str) -> None:
    with _conn_ctx() as conn:
        conn.execute(
            sql_text("INSERT INTO pii_audit (conversation_id, actor, action, at) VALUES (:c, :a, :act, :ts)"),
            {"c": conversation_id, "a": actor, "act": action, "ts": now_iso()},
        )

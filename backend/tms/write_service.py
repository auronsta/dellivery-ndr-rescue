"""Idempotent TMS write ledger with GET-first reconciliation and DB lease recovery."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from typing import Any

from backend.db import (
    acquire_db_lock,
    apply_shipment_snapshot,
    create_write,
    get_write,
    list_recoverable_writes,
    release_db_lock,
    tenant_scope,
    uid,
    update_write,
    with_tx,
)
from backend.tms.client import TmsError


def _safe_parse(value: Any) -> Any:
    if not value:
        return None
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def idempotency_key_for(
    awb: str,
    action: str,
    payload: dict[str, Any] | None,
    *,
    tenant_hash: str | None = None,
) -> str:
    stable = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(stable.encode("utf-8")).hexdigest()[:16]
    if tenant_hash:
        return f"idem-{awb}-{action}-{tenant_hash[:8]}-{digest}"
    return f"idem-{awb}-{action}-{digest}"


async def _dispatch(client: Any, action: str, awb: str, payload: dict[str, Any], key: str) -> Any:
    if action == "reattempt":
        return await client.reattempt(awb, payload, key)
    if action == "address_update":
        return await client.update_address(awb, payload, key)
    if action == "prepaid":
        return await client.set_prepaid(awb, key)
    if action == "rto":
        return await client.confirm_rto(awb, (payload or {}).get("reason") or "Customer declined delivery", key)
    if action == "opt_out":
        return await client.opt_out(awb, key)
    raise ValueError(f"Unknown TMS write action: {action}")


def matches_action(action: str, payload: dict[str, Any] | None, snap: dict[str, Any] | None) -> bool:
    if not snap:
        return False
    p = payload or {}
    if action == "reattempt":
        nxt = snap.get("next_attempt") or {}
        return nxt.get("date") == p.get("date") and nxt.get("slot") == p.get("slot")
    if action == "address_update":
        addr = snap.get("address") or {}
        same_pin = str(addr.get("pincode") or "") == str(p.get("pincode") or "")
        norm = lambda s: re.sub(r"[\W_]+", "", str(s or "").lower(), flags=re.UNICODE)
        return same_pin and norm(addr.get("line1")) == norm(p.get("line1"))
    if action == "prepaid":
        return str(snap.get("payment_mode") or "").upper().startswith("PREPAID")
    if action == "rto":
        return snap.get("status") == "RTO_CONFIRMED"
    if action == "opt_out":
        return snap.get("opted_out") is True
    return False


async def execute_write(
    *,
    client: Any,
    conversation_id: str | None,
    awb: str,
    action: str,
    payload: dict[str, Any] | None,
    tenant_hash: str | None = None,
    tenant_key_hash: str | None = None,
    logger: Any = None,
) -> dict[str, Any]:
    key = idempotency_key_for(awb, action, payload, tenant_hash=tenant_hash)
    tkh = tenant_scope(tenant_key_hash=tenant_key_hash or tenant_hash)
    existing_status: str | None = None
    with with_tx():
        row = get_write(key)
        if row and row.get("status") == "success":
            guard_done = True
            guard_row = row
            attempts = int(row.get("attempts") or 0)
        else:
            guard_done = False
            existing_status = row.get("status") if row else None
            guard_row = row or create_write(
                id=uid("w_"),
                conversation_id=conversation_id,
                awb=awb,
                action=action,
                payload=payload or {},
                idempotency_key=key,
                tenant_key_hash=tkh,
            )
            attempts = int((guard_row or {}).get("attempts") or 0) + 1
            update_write(key, {"attempts": attempts, "status": "pending", "last_error": None})

    if guard_done:
        return {"response": _safe_parse(guard_row.get("response")), "deduped": True, "recovered": False, "idempotencyKey": key}

    # Reconcile via GET before re-POSTing if an earlier attempt left the write in unknown/pending state
    if existing_status in ("unknown", "pending"):
        try:
            snap = await client.get_shipment(awb)
            if matches_action(action, payload, snap):
                update_write(key, {"status": "success", "response": json.dumps(snap), "last_error": "reconciled via GET before retry"})
                apply_shipment_snapshot(snap, tenant_key_hash=tkh)
                return {"response": snap, "deduped": False, "recovered": True, "idempotencyKey": key}
        except Exception:
            pass

    try:
        res = await _dispatch(client, action, awb, payload or {}, key)
        if res is None:
            raise TmsError("Empty response from TMS write", status=200, code="EMPTY_RESPONSE", retryable=True)
        update_write(key, {"status": "success", "response": json.dumps(res)})
        if isinstance(res, dict) and res.get("awb"):
            apply_shipment_snapshot(res, tenant_key_hash=tkh)
        return {"response": res, "deduped": False, "recovered": False, "idempotencyKey": key}
    except Exception as err:
        retryable = bool(getattr(err, "retryable", False))
        code = getattr(err, "code", "ERROR")
        if retryable:
            try:
                snap = await client.get_shipment(awb)
                if matches_action(action, payload, snap):
                    update_write(key, {"status": "success", "response": json.dumps(snap), "last_error": "response lost; verified with GET"})
                    apply_shipment_snapshot(snap, tenant_key_hash=tkh)
                    return {"response": snap, "deduped": False, "recovered": True, "idempotencyKey": key}
            except Exception:
                pass
            update_write(key, {"status": "unknown", "last_error": f"{code}: {err}"})
        else:
            update_write(key, {"status": "failed", "last_error": f"{code}: {err}"})
        raise


async def retry_unknown_writes(
    *,
    client: Any,
    logger: Any = None,
    limit: int = 50,
    stale_ms: int = 30000,
) -> list[dict[str, Any]]:
    rows = list_recoverable_writes(stale_ms=stale_ms, limit=limit)
    owner = f"repair_{os.getpid()}_{secrets.token_hex(3)}"
    results: list[dict[str, Any]] = []
    for row in rows:
        lock_name = f"write:{row['idempotency_key']}"
        if not acquire_db_lock(lock_name, owner, 15000):
            continue
        tkh = row.get("tenant_key_hash") or "default"
        payload = _safe_parse(row.get("payload")) or {}
        try:
            latest = get_write(row["idempotency_key"])
            if not latest or latest.get("status") in ("success", "terminal_error"):
                continue
            try:
                snap = await client.get_shipment(row["awb"])
                if matches_action(row["action"], payload, snap):
                    update_write(row["idempotency_key"], {"status": "success", "response": json.dumps(snap), "last_error": "reconciled via GET"})
                    apply_shipment_snapshot(snap, tenant_key_hash=tkh)
                    results.append({"idempotencyKey": row["idempotency_key"], "ok": True, "recovered": True})
                    continue
            except Exception:
                pass

            res = await execute_write(
                client=client,
                conversation_id=row.get("conversation_id"),
                awb=row["awb"],
                action=row["action"],
                payload=payload,
                tenant_key_hash=tkh,
                logger=logger,
            )
            results.append({"idempotencyKey": row["idempotency_key"], "ok": True, "recovered": res["recovered"]})
        except Exception as err:
            results.append({"idempotencyKey": row["idempotency_key"], "ok": False, "error": str(err)})
        finally:
            release_db_lock(lock_name, owner)
    return results

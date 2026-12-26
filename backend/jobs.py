"""Background asyncio workers for TMS NDR ingestion, reminder/handoff sweeps, and crash write repair."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import secrets
from typing import Any

from backend.agent.agent import Agent
from backend.config import config
from backend.db import acquire_db_lock, get_ndr, list_conversations, meta_get, meta_set, release_db_lock, tenant_scope, upsert_ndr, upsert_shipment_from_ndr
from backend.time_utils import now_iso
from backend.tms.write_service import retry_unknown_writes

logger = logging.getLogger("dellivery.jobs")

_state: dict[str, Any] = {
    "started": False,
    "polling": False,
    "lastPollAt": None,
    "ingested": 0,
    "tasks": [],
}


def job_state() -> dict[str, Any]:
    return {
        "started": _state["started"],
        "polling": _state["polling"],
        "lastPollAt": _state["lastPollAt"],
        "ingested": _state["ingested"],
    }


async def initial_ingest(agent: Agent) -> None:
    if not config.tms_api_key:
        logger.warning("no_tms_key: set TMS_API_KEY to enable ingestion")
        return
    if meta_get("ingested_at"):
        logger.info("already_ingested")
        return
    tkh = tenant_scope(config.tms_api_key)
    client = agent.client(config.tms_api_key)
    rows = await client.get_all_ndrs(status="open")
    for ndr in rows:
        if not ndr.get("awb"):
            continue
        upsert_shipment_from_ndr(ndr, tenant_key_hash=tkh)
        upsert_ndr(ndr, tenant_key_hash=tkh)
    _state["ingested"] = len(rows)
    meta_set("ingested_at", now_iso())
    logger.info("ingest_complete count=%s", len(rows))

    if config.seed_demo:
        recent = sorted(rows, key=lambda r: str(r.get("attempted_at") or ""), reverse=True)[: config.seed_demo_count]
        started = 0
        for ndr in recent:
            try:
                await agent.start_conversation(awb=ndr["awb"], tms_key=config.tms_api_key, ndr=ndr, source="seed")
                started += 1
            except Exception as err:
                logger.warning("seed_conversation_failed awb=%s error=%s", ndr.get("awb"), err)
        meta_set("seeded_at", now_iso())
        logger.info("seed_complete conversations=%s", started)


async def poll_once(agent: Agent) -> dict[str, int]:
    if not config.tms_api_key or _state["polling"]:
        return {"fetched": 0, "started": 0}
    owner = f"poll_{os.getpid()}_{secrets.token_hex(3)}"
    if not acquire_db_lock("jobs:poll_once", owner, 30000):
        return {"fetched": 0, "started": 0}
    _state["polling"] = True
    try:
        tkh = tenant_scope(config.tms_api_key)
        client = agent.client(config.tms_api_key)
        first = await client.get_ndr_page(page=1, per_page=50, status="open")
        rows = list(first.get("data") or []) if isinstance(first, dict) else []
        total = int((first or {}).get("total") or len(rows))
        last_page = max(1, math.ceil(total / 50))
        if last_page > 1:
            last = await client.get_ndr_page(page=last_page, per_page=50, status="open")
            if isinstance(last, dict) and isinstance(last.get("data"), list):
                rows.extend(last["data"])
        unique = {r["ndr_id"]: r for r in rows if isinstance(r, dict) and r.get("ndr_id")}
        started = 0
        for ndr in unique.values():
            existed = get_ndr(ndr["ndr_id"], tenant_key_hash=tkh) is not None
            upsert_shipment_from_ndr(ndr, tenant_key_hash=tkh)
            upsert_ndr(ndr, tenant_key_hash=tkh)
            if not existed and config.auto_start_new:
                try:
                    await agent.start_conversation(awb=ndr["awb"], tms_key=config.tms_api_key, ndr=ndr, source="poll")
                    started += 1
                except Exception as err:
                    logger.warning("auto_start_failed awb=%s error=%s", ndr.get("awb"), err)
        _state["lastPollAt"] = now_iso()
        if unique:
            logger.info("poll_ok fetched=%s started=%s", len(unique), started)
        return {"fetched": len(unique), "started": started}
    finally:
        _state["polling"] = False
        release_db_lock("jobs:poll_once", owner)


async def reminder_sweep(agent: Agent) -> dict[str, int]:
    opened = list_conversations(status="outreach,awaiting,needs_input,pending_confirm", limit=5000)
    reminders = 0
    handoffs = 0
    for conv in opened:
        try:
            if not conv.get("last_customer_message_at") and int(conv.get("reminder_count") or 0) == 0:
                if await agent.send_reminder_if_due(conv["id"]):
                    reminders += 1
            if not conv.get("last_customer_message_at") and int(conv.get("reminder_count") or 0) >= 1:
                if await agent.handoff_if_due(conv["id"]):
                    handoffs += 1
        except Exception as err:
            logger.warning("reminder_sweep_item_failed id=%s error=%s", conv.get("id"), err)
    return {"reminders": reminders, "handoffs": handoffs}


async def _loop_every(seconds: float, fn) -> None:
    while True:
        await asyncio.sleep(seconds)
        try:
            await fn()
        except asyncio.CancelledError:
            raise
        except Exception as err:
            logger.warning("background_loop_error error=%s", err)


async def _boot_sequence(agent: Agent) -> None:
    await asyncio.sleep(1.2)
    if config.tms_api_key:
        try:
            await retry_unknown_writes(client=agent.client(config.tms_api_key), logger=logger, stale_ms=5000)
        except Exception as err:
            logger.warning("startup_write_repair_failed error=%s", err)
    try:
        await initial_ingest(agent)
    except Exception as err:
        logger.warning("initial_ingest_failed error=%s", err)
    try:
        await poll_once(agent)
    except Exception as err:
        logger.warning("poll_failed error=%s", err)


def start_jobs(agent: Agent) -> None:
    if _state["started"]:
        return
    _state["started"] = True
    tasks = [
        asyncio.create_task(_boot_sequence(agent)),
        asyncio.create_task(_loop_every(max(15.0, float(config.poll_interval_sec)), lambda: poll_once(agent))),
        asyncio.create_task(_loop_every(15.0, lambda: reminder_sweep(agent))),
        asyncio.create_task(
            _loop_every(
                60.0,
                lambda: retry_unknown_writes(client=agent.client(config.tms_api_key), logger=logger)
                if config.tms_api_key
                else asyncio.sleep(0),
            )
        ),
    ]
    _state["tasks"] = tasks
    logger.info("jobs_started pollIntervalSec=%s reminderAfterMin=%s", config.poll_interval_sec, config.reminder_after_min)


async def stop_jobs() -> None:
    tasks: list[asyncio.Task[Any]] = _state.get("tasks") or []
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _state["tasks"] = []
    _state["started"] = False

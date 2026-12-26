"""Conversation orchestrator coordinating NDR ingestion, extraction, policy, write-back, and timeline."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import time
from typing import Any, Awaitable, Callable

import httpx
from sqlalchemy.exc import IntegrityError

from backend.agent.extract import extract_intent
from backend.agent.policy import decide
from backend.agent.templates import build_opener, resolution_message, template
from backend.config import config
from backend.db import (
    acquire_db_lock,
    add_message,
    add_timeline,
    brand_config_for,
    claim_reminder,
    create_conversation,
    find_open_conversation,
    get_conversation,
    get_latest_ndr_for_awb,
    get_shipment,
    init_db,
    key_hash,
    list_messages,
    mark_shipment_opted_out,
    release_db_lock,
    tenant_scope,
    update_conversation,
    upsert_ndr,
    upsert_shipment_from_ndr,
)
from backend.lang import detect_language, normalize_language, slot_label
from backend.mask import mask_text
from backend.time_utils import format_date_human, ist_ymd, minutes_between, now_iso
from backend.tms.client import TmsClient
from backend.tms.write_service import execute_write


def _first_name(name: str | None) -> str:
    if not name:
        return "there"
    parts = str(name).strip().split()
    return parts[0] if parts else "there"


def _payment_line(lang: str, amount: Any) -> str:
    lines = {
        "en": f" Please keep ₹{amount} ready.",
        "hi": f" कृपया ₹{amount} नकद तैयार रखें।",
        "ta": f" ₹{amount} பணம் தயாராக வைத்திருக்கவும்.",
        "hinglish": f" Kripya ₹{amount} cash tayyar rakhein.",
    }
    return lines.get(lang, lines["en"])


def _follow_up_line(lang: str) -> str:
    lines = {
        "en": " When should we deliver? Reply with a day and slot.",
        "hi": " हम कब डिलीवर करें? कृपया दिन और समय बताएँ।",
        "ta": " எப்போது டெலிவர் செய்யவும்? நாள் மற்றும் நேரத்தை பதிலளிக்கவும்.",
        "hinglish": " Hum kab deliver karein? Din aur slot batayein.",
    }
    return lines.get(lang, lines["en"])


class Agent:
    def __init__(
        self,
        *,
        db_path: str | None = None,
        client_factory: Callable[[str], Any] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        init_db(db_path or config.db_path)
        self.client_factory = client_factory or (lambda tms_key: TmsClient(base_url=config.tms_base_url, api_key=tms_key, logger=logger))
        self.logger = logger or logging.getLogger("dellivery.agent")
        self._locks: dict[tuple[int, str], asyncio.Lock] = {}
        self.pincode_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def client(self, tms_key: str) -> Any:
        return self.client_factory(tms_key)

    def _lock_for(self, key: str) -> asyncio.Lock:
        loop_id = id(asyncio.get_running_loop())
        lk = self._locks.get((loop_id, key))
        if lk is None:
            lk = asyncio.Lock()
            self._locks[(loop_id, key)] = lk
        return lk

    @contextlib.asynccontextmanager
    async def _with_lock(self, key: str):
        async with self._lock_for(key):
            owner = f"ag_{os.getpid()}_{secrets.token_hex(4)}"
            lock_name = f"agent:{key}"
            deadline = time.monotonic() + 45.0
            while not acquire_db_lock(lock_name, owner, 45000):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring lock {lock_name}")
                await asyncio.sleep(0.025)
            try:
                yield
            finally:
                release_db_lock(lock_name, owner)

    async def start_conversation(
        self,
        *,
        awb: str,
        tms_key: str,
        ndr: dict[str, Any] | None = None,
        source: str = "api",
    ) -> dict[str, Any]:
        async with self._with_lock(f"start:{awb}:{key_hash(tms_key)}"):
            tkh = tenant_scope(tms_key)
            client = self.client(tms_key)
            event = ndr
            if event is None:
                if source == "eval":
                    event = await client.get_ndr_by_awb(awb)
                else:
                    local = get_latest_ndr_for_awb(awb, tenant_key_hash=tkh)
                    event = json.loads(local["raw"]) if local else await client.get_ndr_by_awb(awb)
            if not event:
                raise ValueError(f"No NDR found for AWB {awb}")
            if not event.get("awb"):
                event["awb"] = awb

            upsert_shipment_from_ndr(event, tenant_key_hash=tkh)
            upsert_ndr(event, tenant_key_hash=tkh)

            shipment = get_shipment(awb, tenant_key_hash=tkh)
            # In eval/multi-tenant mode, honor the caller tenant's NDR opted_out flag rather than a cross-tenant AWB collision
            is_opted_out = bool(event.get("opted_out")) if source == "eval" else bool(shipment and shipment.get("opted_out"))
            if is_opted_out:
                add_timeline(awb, None, "outreach_suppressed_opted_out", {"source": source}, "agent", tenant_key_hash=tkh)
                return {"conversation": None, "messages": [], "suppressed": True}

            existing = find_open_conversation(awb, key_hash(tms_key), source)
            if existing:
                msgs = [{"text": m["text"]} for m in list_messages(existing["id"]) if m["sender"] == "agent"]
                return {"conversation": existing, "messages": msgs, "reused": True}

            brand_cfg = brand_config_for(event.get("brand"))
            preferred = normalize_language((event.get("customer") or {}).get("preferred_language"))
            language = preferred or "en"
            allowed_langs = brand_cfg.get("languages") or []
            if allowed_langs and language not in allowed_langs:
                language = allowed_langs[0]

            cid = f"c_{int(time.time() * 1000):x}{secrets.token_hex(3)}"
            try:
                conv = create_conversation(
                    id=cid,
                    awb=awb,
                    ndr=event,
                    language=language,
                    tms_key=tms_key,
                    tenant_key_hash=tkh,
                    source=source,
                )
            except IntegrityError:
                race = find_open_conversation(awb, key_hash(tms_key), source)
                if race:
                    msgs = [{"text": m["text"]} for m in list_messages(race["id"]) if m["sender"] == "agent"]
                    return {"conversation": race, "messages": msgs, "reused": True}
                raise

            item = (((event.get("items") or [{}])[0]).get("name")) or "order"
            opener = build_opener(
                event.get("reason_code"),
                language,
                {
                    "name": _first_name((event.get("customer") or {}).get("name")),
                    "brand": event.get("brand") or "Dellivery",
                    "item": item,
                    "tone": brand_cfg.get("tone"),
                    "signature": brand_cfg.get("signature"),
                },
            )
            sent = self.send_agent_message(conv["id"], opener, "outreach", language)
            ts = now_iso()
            update_conversation(
                conv["id"],
                {
                    "status": "outreach",
                    "started_at": ts,
                    "last_message_at": ts,
                    "language": language,
                    "brand": event.get("brand"),
                    "reason_code": event.get("reason_code"),
                    "ndr_id": event.get("ndr_id"),
                },
            )
            add_timeline(awb, conv["id"], "conversation_started", {"reason": event.get("reason_code"), "language": language, "source": source}, "agent", tenant_key_hash=tkh)
            add_timeline(awb, conv["id"], "outreach_sent", {"channel": "chat", "language": language}, "agent", tenant_key_hash=tkh)
            return {"conversation": get_conversation(conv["id"]), "messages": [{"text": sent["text"]}], "reused": False}

    async def handle_customer_message(
        self,
        *,
        conversation_id: str,
        text: str,
        tms_key: str | None = None,
    ) -> dict[str, Any]:
        async with self._with_lock(f"conv:{conversation_id}"):
            conv = get_conversation(conversation_id)
            if not conv:
                raise ValueError(f"Conversation {conversation_id} not found")
            tkh = conv.get("tenant_key_hash") or "default"
            client = self.client(tms_key or conv.get("tms_key") or "")

            add_message(conversation_id=conversation_id, sender="customer", kind="customer", text=text, masked_text=mask_text(text))
            ts = now_iso()
            update_conversation(conversation_id, {"last_message_at": ts, "last_customer_message_at": ts})
            add_timeline(conv["awb"], conversation_id, "message_received", {"channel": "chat"}, "customer", tenant_key_hash=tkh)

            if conv["status"] == "opted_out":
                add_timeline(conv["awb"], conversation_id, "message_suppressed_opted_out", {}, "agent", tenant_key_hash=tkh)
                return {"messages": []}
            if conv["status"] == "closed":
                add_timeline(conv["awb"], conversation_id, "message_suppressed_closed", {}, "agent", tenant_key_hash=tkh)
                return {"messages": []}
            if conv.get("takeover_by"):
                add_timeline(conv["awb"], conversation_id, "message_queued_for_ops", {"agent": conv["takeover_by"]}, "system", tenant_key_hash=tkh)
                return {"messages": []}

            language = detect_language(text, conv.get("language"))
            shipment = get_shipment(conv["awb"], tenant_key_hash=tkh)
            ndr_row = get_latest_ndr_for_awb(conv["awb"], tenant_key_hash=tkh) if conv.get("ndr_id") else None
            ndr = json.loads(ndr_row["raw"]) if ndr_row else None
            agent_msgs = [m["text"] for m in list_messages(conversation_id) if m["sender"] == "agent"]
            last_agent = agent_msgs[-1] if agent_msgs else ""
            pending = conv.get("pending_json")

            usage = {"prompt": 0.0, "completion": 0.0, "cost": 0.0}

            def sink(u: dict[str, Any]) -> None:
                usage["prompt"] += float(u.get("promptTokens") or 0)
                usage["completion"] += float(u.get("completionTokens") or 0)
                usage["cost"] += float(u.get("costPaise") or 0)

            extracted = await extract_intent(
                text=text,
                conv=conv,
                ndr=ndr,
                shipment=shipment,
                pending=pending,
                last_agent_message=mask_text(last_agent),
                usage_sink=sink,
            )
            extraction = extracted["extraction"]
            lang = extracted["language"] or language

            if conv["status"] == "resolved" and extraction.get("intent") not in {"reattempt", "address_update", "prepaid", "rto", "opt_out"}:
                add_timeline(conv["awb"], conversation_id, "message_after_resolved", {}, "agent", tenant_key_hash=tkh)
                self.bump_usage(conversation_id, usage, 1)
                return {"messages": []}

            brand_cfg = brand_config_for(conv.get("brand"))
            decision = await decide(
                conv=conv,
                shipment=shipment,
                ndr=ndr,
                text=text,
                extraction=extraction,
                lang=lang,
                check_pincode=lambda pin: self.check_pincode(client, pin),
                today=ist_ymd(),
            )

            if decision.get("write") and decision["write"]["action"] not in (brand_cfg.get("allowed_actions") or []):
                denied = template("action_not_allowed", lang, {"brand": conv.get("brand")})
                sent = self.send_agent_message(conversation_id, denied, "reply", lang)
                update_conversation(conversation_id, {"status": "needs_input", "pending_json": None})
                add_timeline(conv["awb"], conversation_id, "action_blocked_by_brand", {"action": decision["write"]["action"]}, "agent", tenant_key_hash=tkh)
                self.bump_usage(conversation_id, usage, 1)
                return {"messages": [{"text": sent["text"]}]}

            patch: dict[str, Any] = {"language": lang}
            if decision.get("outcome") and not decision.get("write"):
                patch["outcome_action"] = decision["outcome"]["action"]
                patch["outcome_json"] = json.dumps({**decision["outcome"], "actions": [decision["outcome"]["action"]]})
            if decision.get("clearPending"):
                patch["pending_json"] = None
            if decision.get("pending"):
                patch["pending_json"] = json.dumps(decision["pending"])
            if decision.get("status"):
                patch["status"] = decision["status"]

            replies: list[str] = []
            if decision.get("type") == "execute" and decision.get("write"):
                write_req = decision["write"]
                add_timeline(conv["awb"], conversation_id, "tms_write_started", {"action": write_req["action"]}, "agent", tenant_key_hash=tkh)
                try:
                    result = await execute_write(
                        client=client,
                        conversation_id=conversation_id,
                        awb=conv["awb"],
                        action=write_req["action"],
                        payload=write_req.get("payload") or {},
                        tenant_hash=conv.get("tms_key_hash"),
                        tenant_key_hash=tkh,
                        logger=self.logger,
                    )
                    add_timeline(
                        conv["awb"],
                        conversation_id,
                        "tms_write_succeeded",
                        {"action": write_req["action"], "idempotencyKey": result["idempotencyKey"], "recovered": result["recovered"]},
                        "agent",
                        tenant_key_hash=tkh,
                    )
                    patch["status"] = decision["status"]
                    patch["outcome_action"] = decision["outcome"]["action"]
                    patch["outcome_json"] = json.dumps({**decision["outcome"], "actions": [decision["outcome"]["action"]]})
                    patch["pending_json"] = None
                    patch["resolved_at"] = now_iso() if decision["status"] in ("resolved", "opted_out") else conv.get("resolved_at")
                    text_out = self.resolution_text(
                        decision["outcome"]["action"],
                        conv=conv,
                        shipment=get_shipment(conv["awb"], tenant_key_hash=tkh),
                        lang=lang,
                        response=result.get("response"),
                        params=decision["outcome"],
                    )
                    replies.append(self.send_agent_message(conversation_id, text_out, "reply", lang)["text"])
                    add_timeline(conv["awb"], conversation_id, "resolved", {"action": decision["outcome"]["action"]}, "agent", tenant_key_hash=tkh)
                except Exception as err:
                    add_timeline(conv["awb"], conversation_id, "tms_write_failed", {"action": write_req["action"], "error": str(err)}, "agent", tenant_key_hash=tkh)
                    if write_req["action"] == "opt_out":
                        mark_shipment_opted_out(conv["awb"], now_iso(), tenant_key_hash=tkh)
                        patch["status"] = "opted_out"
                        patch["outcome_action"] = "opt_out"
                        patch["outcome_json"] = json.dumps({**decision["outcome"], "actions": ["opt_out"], "tms_sync_pending": True})
                        patch["pending_json"] = None
                        patch["resolved_at"] = now_iso()
                        replies.append(self.send_agent_message(conversation_id, template("opt_out_confirm", lang, {}), "reply", lang)["text"])
                        add_timeline(conv["awb"], conversation_id, "opt_out_enforced_locally", {"reason": str(err)}, "agent", tenant_key_hash=tkh)
                    else:
                        patch["status"] = "handoff"
                        patch["pending_json"] = None
                        replies.append(self.send_agent_message(conversation_id, template("write_failed", lang, {}), "reply", lang)["text"])
            elif decision.get("template"):
                tmpl = decision["template"]
                text_out = template(tmpl["key"], lang, tmpl.get("params") or {})
                replies.append(self.send_agent_message(conversation_id, text_out, "reply", lang)["text"])
                if decision.get("status"):
                    patch["status"] = decision["status"]

            if decision.get("timelineEvent"):
                add_timeline(conv["awb"], conversation_id, decision["timelineEvent"], decision.get("timelineDetail") or {}, "agent", tenant_key_hash=tkh)

            update_conversation(conversation_id, patch)
            self.bump_usage(conversation_id, usage, 1)
            return {"messages": [{"text": r} for r in replies]}

    async def send_reminder_if_due(self, conversation_id: str, *, force: bool = False) -> dict[str, Any] | None:
        async with self._with_lock(f"conv:{conversation_id}"):
            conv = get_conversation(conversation_id)
            if not conv:
                return None
            tkh = conv.get("tenant_key_hash") or "default"
            if (get_shipment(conv["awb"], tenant_key_hash=tkh) or {}).get("opted_out"):
                return None
            if conv["status"] not in ("outreach", "awaiting", "needs_input", "pending_confirm"):
                return None
            if (conv.get("reminder_count") or 0) >= 1:
                return None
            if conv.get("last_customer_message_at"):
                return None
            if not force and conv.get("started_at") and minutes_between(conv["started_at"]) < config.reminder_after_min:
                return None
            if not claim_reminder(conversation_id, now_iso()):
                return None

            lang = conv.get("language") or "en"
            ndr_row = get_latest_ndr_for_awb(conv["awb"], tenant_key_hash=tkh) if conv.get("ndr_id") else None
            ndr = json.loads(ndr_row["raw"]) if ndr_row else {}
            text_out = template(
                "reminder",
                lang,
                {
                    "name": _first_name((ndr.get("customer") or {}).get("name")),
                    "brand": conv.get("brand") or "Dellivery",
                    "item": (((ndr.get("items") or [{}])[0]).get("name")) or "order",
                },
            )
            sent = self.send_agent_message(conversation_id, text_out, "reminder", lang)
            add_timeline(conv["awb"], conversation_id, "reminder_sent", {"channel": "chat"}, "agent", tenant_key_hash=tkh)
            return sent

    async def handoff_if_due(self, conversation_id: str, *, force: bool = False) -> bool:
        async with self._with_lock(f"conv:{conversation_id}"):
            conv = get_conversation(conversation_id)
            if not conv:
                return False
            tkh = conv.get("tenant_key_hash") or "default"
            if conv["status"] not in ("outreach", "awaiting", "needs_input", "pending_confirm"):
                return False
            if conv.get("last_customer_message_at"):
                return False
            if (conv.get("reminder_count") or 0) < 1:
                return False
            anchor = conv.get("reminder_sent_at") or conv.get("started_at")
            if not force and anchor and minutes_between(anchor) < max(1.0, config.handoff_after_min - config.reminder_after_min):
                return False

            update_conversation(
                conversation_id,
                {
                    "status": "handoff",
                    "pending_json": None,
                    "outcome_action": "no_reply",
                    "outcome_json": json.dumps({"action": "no_reply", "reason": "no_reply_after_reminder", "at": now_iso()}),
                },
            )
            add_timeline(conv["awb"], conversation_id, "handoff_to_ops", {"reason": "no_reply_after_reminder"}, "system", tenant_key_hash=tkh)
            return True

    @contextlib.contextmanager
    def _with_sync_conv_lock(self, conversation_id: str):
        owner = f"ops_{os.getpid()}_{secrets.token_hex(4)}"
        lock_name = f"agent:conv:{conversation_id}"
        deadline = time.monotonic() + 20.0
        while not acquire_db_lock(lock_name, owner, 20000):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out acquiring lock {lock_name}")
            time.sleep(0.02)
        try:
            yield
        finally:
            release_db_lock(lock_name, owner)

    def takeover(self, conversation_id: str, actor: str | None = None) -> dict[str, Any] | None:
        with self._with_sync_conv_lock(conversation_id):
            conv = get_conversation(conversation_id)
            if not conv:
                raise ValueError("Conversation not found")
            tkh = conv.get("tenant_key_hash") or "default"
            who = actor or config.demo_ops_name
            update_conversation(conversation_id, {"status": "handoff", "takeover_by": who, "takeover_at": now_iso(), "pending_json": None})
            add_timeline(conv["awb"], conversation_id, "takeover", {"actor": who}, "ops", tenant_key_hash=tkh)
            return get_conversation(conversation_id)

    def release(self, conversation_id: str, actor: str | None = None) -> dict[str, Any] | None:
        with self._with_sync_conv_lock(conversation_id):
            conv = get_conversation(conversation_id)
            if not conv:
                raise ValueError("Conversation not found")
            tkh = conv.get("tenant_key_hash") or "default"
            who = actor or config.demo_ops_name
            update_conversation(conversation_id, {"status": "awaiting", "takeover_by": None, "takeover_at": None})
            add_timeline(conv["awb"], conversation_id, "takeover_released", {"actor": who}, "ops", tenant_key_hash=tkh)
            return get_conversation(conversation_id)

    def ops_message(self, conversation_id: str, text: str, actor: str | None = None) -> dict[str, Any]:
        conv = get_conversation(conversation_id)
        if not conv:
            raise ValueError("Conversation not found")
        tkh = conv.get("tenant_key_hash") or "default"
        if conv["status"] == "opted_out" or (get_shipment(conv["awb"], tenant_key_hash=tkh) or {}).get("opted_out"):
            raise RuntimeError("Customer opted out; messages are suppressed")
        who = actor or config.demo_ops_name
        sent = self.send_agent_message(conversation_id, text, "ops", conv.get("language") or "en")
        add_timeline(conv["awb"], conversation_id, "ops_message_sent", {"actor": who}, "ops", tenant_key_hash=tkh)
        return sent

    async def escalate_voice_call(self, conversation_id: str, actor: str | None = None) -> dict[str, Any]:
        conv = get_conversation(conversation_id)
        if not conv:
            raise ValueError("Conversation not found")
        tkh = conv.get("tenant_key_hash") or "default"
        if conv["status"] == "opted_out" or (get_shipment(conv["awb"], tenant_key_hash=tkh) or {}).get("opted_out"):
            raise RuntimeError("Customer opted out; voice calls are suppressed")
        who = actor or config.demo_ops_name
        payload = {
            "conversation_id": conv["id"],
            "awb": conv["awb"],
            "brand": conv.get("brand"),
            "reason_code": conv.get("reason_code"),
            "language": conv.get("language"),
            "actor": who,
            "at": now_iso(),
        }
        mode = "simulated"
        webhook_status: int | None = None
        if config.voice_webhook_url:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(config.voice_webhook_url, json=payload)
            mode = "webhook"
            webhook_status = res.status_code
        add_timeline(conv["awb"], conversation_id, "voice_escalation_queued", {"mode": mode, "webhookStatus": webhook_status, "actor": who, "language": conv.get("language")}, "ops", tenant_key_hash=tkh)
        return {"ok": True, "mode": mode, "webhook_status": webhook_status}

    def send_agent_message(self, conversation_id: str, text: str, kind: str, lang: str) -> dict[str, Any]:
        conv = get_conversation(conversation_id)
        msg = add_message(conversation_id=conversation_id, sender="agent", kind=kind, text=text, masked_text=mask_text(text), meta={"language": lang})
        update_conversation(conversation_id, {"last_message_at": now_iso(), "messages_sent": int((conv or {}).get("messages_sent") or 0) + 1})
        return msg

    async def check_pincode(self, client: Any, pincode: str) -> dict[str, Any]:
        cache_key = (str(getattr(client, "api_key", "") or ""), pincode)
        if cache_key in self.pincode_cache:
            return self.pincode_cache[cache_key]
        for attempt in range(2):
            try:
                res = await client.check_pincode(pincode)
                out = {"pincode": pincode, "valid": bool((res or {}).get("valid")), "serviceable": bool((res or {}).get("serviceable"))}
                self.pincode_cache[cache_key] = out
                return out
            except Exception:
                await asyncio.sleep(0.4 * (attempt + 1))
        return {"pincode": pincode, "valid": False, "serviceable": False, "unverified": True}

    def resolution_text(
        self,
        action: str,
        *,
        conv: dict[str, Any],
        shipment: dict[str, Any] | None,
        lang: str,
        response: dict[str, Any] | None,
        params: dict[str, Any],
    ) -> str:
        cod = (shipment or {}).get("cod_amount")
        is_cod = ((shipment or {}).get("payment_mode") or "COD") == "COD"
        amount_line = _payment_line(lang, cod) if is_cod and cod else ""
        if action == "reattempt":
            return resolution_message(
                "reattempt",
                lang,
                {
                    "brand": conv.get("brand") or "Dellivery",
                    "date": format_date_human(params.get("date"), lang),
                    "slot": slot_label(params.get("slot") or "", lang),
                    "paymentLine": amount_line,
                },
            )
        if action == "address_update":
            return resolution_message("address_update", lang, {"brand": conv.get("brand") or "Dellivery", "paymentLine": _follow_up_line(lang)})
        if action == "prepaid":
            return resolution_message("prepaid", lang, {"link": (response or {}).get("payment_link") or "the Dellivery app"})
        if action == "rto":
            return resolution_message("rto", lang, {"brand": conv.get("brand") or "Dellivery"})
        if action == "opt_out":
            return template("opt_out_confirm", lang, {})
        return template("fallback", lang, {})

    def bump_usage(self, conversation_id: str, usage: dict[str, float], calls: int) -> None:
        conv = get_conversation(conversation_id)
        if not conv:
            return
        update_conversation(
            conversation_id,
            {
                "llm_calls": int(conv.get("llm_calls") or 0) + calls,
                "llm_prompt_tokens": int(conv.get("llm_prompt_tokens") or 0) + round(usage.get("prompt") or 0),
                "llm_completion_tokens": int(conv.get("llm_completion_tokens") or 0) + round(usage.get("completion") or 0),
                "llm_cost_paise": float(conv.get("llm_cost_paise") or 0) + float(usage.get("cost") or 0),
            },
        )

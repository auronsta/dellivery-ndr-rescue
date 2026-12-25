"""API response serialization ensuring all customer PII stays masked by default."""

from __future__ import annotations

import json
from typing import Any

from backend.db import brand_config_for
from backend.mask import mask_address_line, mask_contact_only, mask_name, mask_phone, mask_text
from backend.security import chat_token_for


def _safe_parse(value: Any) -> Any:
    if not value:
        return None
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def conversation_summary(row: dict[str, Any], last_message: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "awb": row["awb"],
        "brand": row.get("brand"),
        "reason_code": row.get("reason_code"),
        "language": row.get("language"),
        "status": row.get("status"),
        "outcome_action": row.get("outcome_action"),
        "outcome_json": row.get("outcome_json"),
        "customer_name": mask_name(row.get("customer_name")),
        "customer_phone": mask_phone(row.get("customer_phone")),
        "started_at": row.get("started_at"),
        "last_message_at": row.get("last_message_at"),
        "resolved_at": row.get("resolved_at"),
        "reminder_count": row.get("reminder_count"),
        "takeover_by": row.get("takeover_by"),
        "messages_sent": row.get("messages_sent"),
        "llm_calls": row.get("llm_calls"),
        "llm_cost_paise": round(float(row.get("llm_cost_paise") or 0)),
        "chat_token": chat_token_for(row["id"]),
        "last_message": (
            {
                "sender": last_message["sender"],
                "text": last_message.get("masked_text") or mask_text(last_message.get("text")),
                "at": last_message["created_at"],
            }
            if last_message
            else None
        ),
    }


def conversation_detail(
    conv: dict[str, Any],
    messages: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    writes: list[dict[str, Any]],
    shipment: dict[str, Any] | None,
    *,
    for_customer: bool = False,
    attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    enriched = {
        **conv,
        "customer_name": conv.get("customer_name") or (shipment or {}).get("customer_name"),
        "customer_phone": conv.get("customer_phone") or (shipment or {}).get("customer_phone"),
    }
    if for_customer:
        return {
            "conversation": {
                "id": conv["id"],
                "awb": conv["awb"],
                "brand": conv.get("brand"),
                "language": conv.get("language"),
                "status": conv.get("status"),
                "outcome_action": conv.get("outcome_action"),
                "started_at": conv.get("started_at"),
                "last_message_at": conv.get("last_message_at"),
                "resolved_at": conv.get("resolved_at"),
            },
            "messages": [
                {
                    "id": m["id"],
                    "sender": m["sender"],
                    "kind": m["kind"],
                    "text": mask_contact_only(m["text"]),
                    "at": m["created_at"],
                }
                for m in messages
            ],
            "shipment": (
                {
                    "awb": shipment["awb"],
                    "brand": shipment["brand"],
                    "status": shipment["status"],
                    "payment_mode": shipment.get("payment_mode"),
                    "cod_amount": shipment.get("cod_amount"),
                    "address_line1": mask_address_line(shipment.get("address_line1")),
                    "address_city": shipment.get("address_city"),
                    "address_pincode": shipment.get("address_pincode"),
                    "next_attempt_date": shipment.get("next_attempt_date"),
                    "next_attempt_slot": shipment.get("next_attempt_slot"),
                    "opted_out": bool(shipment.get("opted_out")),
                }
                if shipment
                else None
            ),
        }

    return {
        "conversation": {
            **conversation_summary(enriched, messages[-1] if messages else None),
            "pending_json": conv.get("pending_json"),
            "llm_prompt_tokens": conv.get("llm_prompt_tokens"),
            "llm_completion_tokens": conv.get("llm_completion_tokens"),
        },
        "messages": [
            {
                "id": m["id"],
                "sender": m["sender"],
                "kind": m["kind"],
                "text": mask_contact_only(m["text"]) if for_customer else (m.get("masked_text") or mask_text(m.get("text"))),
                "at": m["created_at"],
                "meta": _safe_parse(m.get("meta")),
            }
            for m in messages
        ],
        "timeline": [
            {
                "event": t["event"],
                "detail": _safe_parse(t.get("detail")),
                "source": t["source"],
                "at": t["at"],
            }
            for t in timeline
        ],
        "writes": [
            {
                "action": w["action"],
                "status": w["status"],
                "attempts": w["attempts"],
                "idempotency_key": w["idempotency_key"],
                "last_error": w.get("last_error"),
                "at": w["updated_at"],
            }
            for w in writes
        ],
        "shipment": (
            {
                "awb": shipment["awb"],
                "brand": shipment["brand"],
                "status": shipment["status"],
                "payment_mode": shipment.get("payment_mode"),
                "cod_amount": shipment.get("cod_amount"),
                "address_line1": mask_address_line(shipment.get("address_line1")),
                "address_city": shipment.get("address_city"),
                "address_pincode": shipment.get("address_pincode"),
                "next_attempt_date": shipment.get("next_attempt_date"),
                "next_attempt_slot": shipment.get("next_attempt_slot"),
                "opted_out": bool(shipment.get("opted_out")),
            }
            if shipment
            else None
        ),
        "attempts": [
            {
                "ndr_id": a["ndr_id"],
                "reason_code": a["reason_code"],
                "courier_remark": a.get("courier_remark"),
                "attempt_no": a.get("attempt_no"),
                "attempted_at": a.get("attempted_at"),
            }
            for a in (attempts or [])
        ],
        "brand_config": brand_config_for(conv.get("brand")),
    }

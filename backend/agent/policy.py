"""Deterministic policy state machine guarding business rules, dates, pincodes, promises, and confirmations."""

from __future__ import annotations

import re
from datetime import date as dt_date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from backend.agent.extract import _is_unambiguous_confirm
from backend.lang import asks_for_promise, is_stop_request, looks_abusive, slot_from_text
from backend.mask import CARD_RE, CVV_RE
from backend.time_utils import add_days, day_of_week, format_date_human, is_valid_reattempt_date, ist_ymd, nearest_valid_date

_DAY_WORDS = [
    (re.compile(r"\bday after tomorrow\b", re.IGNORECASE), 2),
    (re.compile(r"\btomorrow\b", re.IGNORECASE), 1),
    (re.compile(r"\btoday\b", re.IGNORECASE), 0),
    (re.compile(r"\bparso\b", re.IGNORECASE), 2),
    (re.compile(r"\bkal\b", re.IGNORECASE), 1),
    (re.compile(r"\baaj\b", re.IGNORECASE), 0),
    (re.compile(r"परसों"), 2),
    (re.compile(r"कल"), 1),
    (re.compile(r"आज"), 0),
    (re.compile(r"நாளை\s*மறுநாள்"), 2),
    (re.compile(r"நாளை"), 1),
    (re.compile(r"இன்று"), 0),
]

_WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
_ADDR_PREFIX_RE = re.compile(r"^(?:the\s+)?(?:address|पता|முகவரி)\s*(?:galat|wrong|incorrect|गलत|तवறு|update|bad)?\s*(?:hai|है|ஆகும்)?\s*[.:,-]?\s*", re.IGNORECASE)
_CONFIRM_RE = re.compile(r"^(?:yes|yep|yeah|haan|ha|correct|sahi|thik|theek|ok|okay|done|confirm|हाँ|हां|सही|ठीक|कर दो|ஆம்|சரி)(?:\s|$|[,.!?।])", re.IGNORECASE)
_DENY_RE = re.compile(r"^(?:no|nahi|nahin|nope|cancel|मत|नहीं|வேண்டாம்)(?:\s|$|[,.!?।])", re.IGNORECASE)

_SLOT_SAFE = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
}

_BASE_DECISION: dict[str, Any] = {
    "pending": None,
    "clearPending": False,
    "outcome": None,
    "status": None,
    "write": None,
    "template": None,
    "timelineEvent": None,
    "timelineDetail": None,
}


def extract_pincode(text: str | None) -> dict[str, Any] | None:
    t = str(text or "")
    m = re.search(r"(?:pincode|pin\s*code|pin|पिनकोड|पिन कोड|பின்கோடு|zip)\s*[:\-]?\s*(\d{3}\s+\d{3}|\d{4,8})", t, re.IGNORECASE)
    if not m:
        m = re.search(r"(?<!\d)(\d{3}\s+\d{3})(?!\d)", t)
    if not m:
        m = re.search(r"\b(\d{6})\b", t)
    if not m:
        return None
    val = re.sub(r"\s+", "", m.group(1))
    return {"value": val, "validFormat": bool(re.match(r"^\d{6}$", val))}


def parse_date_from_text(text: str | None, today: str | None = None) -> str | None:
    t = str(text or "")
    today_ymd = today or ist_ymd()
    for pat, offset in _DAY_WORDS:
        if pat.search(t):
            return add_days(today_ymd, offset)
    lower = t.lower()
    for idx, wd in enumerate(_WEEKDAYS):
        if re.search(rf"\b{wd}\b", lower, re.IGNORECASE):
            current = day_of_week(today_ymd)
            diff = (idx - current + 7) % 7
            if diff == 0:
                diff = 7
            return add_days(today_ymd, diff)
    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    if iso:
        return iso.group(1)
    # Avoid misreading flat/house/plot slash numbers (e.g. "Flat 12/4") as dd/mm dates
    cleaned_for_dmy = re.sub(
        r"\b(?:flat|house|plot|apt|apartment|door|room|h\.?\s*no\.?|no\.?)\s*[:#-]?\s*\d{1,3}\s*[\/\-]\s*\d{1,3}\b",
        " ",
        t,
        flags=re.IGNORECASE,
    )
    dmy = re.search(r"\b(\d{1,2})[\/\-](\d{1,2})\b", cleaned_for_dmy)
    if dmy:
        day_n, mon_n = int(dmy.group(1)), int(dmy.group(2))
        try:
            today_d = dt_date.fromisoformat(today_ymd)
            cand = dt_date(today_d.year, mon_n, day_n)
            if cand < today_d - timedelta(days=30):
                cand = dt_date(today_d.year + 1, mon_n, day_n)
            return cand.isoformat()
        except ValueError:
            return "INVALID_DATE"
    return None


def _valid_slot(slot: str | None) -> str | None:
    return slot if slot in ("morning", "afternoon", "evening") else None


def _clean_address_text(value: str | None) -> str:
    s = _ADDR_PREFIX_RE.sub("", str(value or ""))
    s = re.sub(r"\s*(?:full\s+address|पूरा\s+पता|முழு\s+முகவரி)\s*[:：]?\s*", " ", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()


def _normalize_address_fields(extraction: dict[str, Any] | None, shipment: dict[str, Any] | None) -> dict[str, str]:
    address = (extraction or {}).get("address") or {}
    line1 = _clean_address_text(address.get("line1"))
    landmark = re.sub(r"\s{2,}", " ", str(address.get("landmark") or "")).strip()
    if not landmark:
        m = re.search(r"(?:near|ke paas|ke pass|के पास|அருகில்|landmark)\s+(.+)$", line1, re.IGNORECASE)
        if m:
            landmark = re.sub(r"[,.]$", "", m.group(1)).strip()
    return {
        "line1": re.sub(r"[,.]+$", "", line1).strip(),
        "landmark": re.sub(r"[,.]+$", "", landmark).strip(),
        "city": address.get("city") or (shipment or {}).get("address_city") or "",
        "pincode": str(address.get("pincode") or ""),
    }


def _slot_label_safe(slot: str, lang: str) -> str:
    return _SLOT_SAFE.get(lang, {}).get(slot, slot)


def _confirm_pending(pending: dict[str, Any], now: datetime) -> dict[str, Any]:
    now_iso_s = now.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    ptype = pending.get("type")
    params = pending.get("params") or {}
    if ptype == "reattempt":
        if not params.get("date") or not params.get("slot"):
            return {**_BASE_DECISION, "type": "reply", "template": {"key": "ask_slot", "params": {}}, "timelineEvent": "proposal_incomplete"}
        return {
            **_BASE_DECISION,
            "type": "execute",
            "pending": None,
            "clearPending": True,
            "outcome": {"action": "reattempt", **params, "at": now_iso_s},
            "status": "resolved",
            "write": {
                "action": "reattempt",
                "payload": {"date": params["date"], "slot": params["slot"], "note": params.get("note") or "Confirmed by customer on chat"},
            },
            "timelineEvent": "action_confirmed",
            "timelineDetail": {"action": "reattempt", "date": params["date"], "slot": params["slot"]},
        }
    if ptype == "address_update":
        if not params.get("line1") or not re.match(r"^\d{6}$", str(params.get("pincode") or "")):
            return {**_BASE_DECISION, "type": "reply", "template": {"key": "ask_address", "params": {}}, "timelineEvent": "proposal_incomplete"}
        return {
            **_BASE_DECISION,
            "type": "execute",
            "pending": None,
            "clearPending": True,
            "outcome": {"action": "address_update", **params, "at": now_iso_s},
            "status": "resolved",
            "write": {"action": "address_update", "payload": params},
            "timelineEvent": "action_confirmed",
            "timelineDetail": {"action": "address_update", "pincode": params["pincode"]},
        }
    if ptype == "prepaid":
        return {
            **_BASE_DECISION,
            "type": "execute",
            "pending": None,
            "clearPending": True,
            "outcome": {"action": "prepaid", "at": now_iso_s},
            "status": "resolved",
            "write": {"action": "prepaid", "payload": {}},
            "timelineEvent": "action_confirmed",
            "timelineDetail": {"action": "prepaid"},
        }
    if ptype == "rto":
        return {
            **_BASE_DECISION,
            "type": "execute",
            "pending": None,
            "clearPending": True,
            "outcome": {"action": "rto", "at": now_iso_s},
            "status": "resolved",
            "write": {"action": "rto", "payload": {"reason": params.get("reason") or "Customer declined delivery"}},
            "timelineEvent": "action_confirmed",
            "timelineDetail": {"action": "rto"},
        }
    return {**_BASE_DECISION, "type": "reply", "template": {"key": "fallback", "params": {}}}


async def _handle_address(
    *,
    shipment: dict[str, Any] | None,
    extraction: dict[str, Any] | None,
    pending: dict[str, Any] | None,
    check_pincode: Callable[[str], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    fields = _normalize_address_fields(extraction, shipment)
    pp = (pending or {}).get("params") or {}
    merged = {
        "line1": fields["line1"] or pp.get("line1") or "",
        "landmark": fields["landmark"] or pp.get("landmark") or "",
        "city": fields["city"] or pp.get("city") or (shipment or {}).get("address_city") or "",
        "pincode": fields["pincode"] or pp.get("pincode") or "",
    }
    raw_pin = extract_pincode((extraction or {}).get("rawText") or "") or (
        {"value": fields["pincode"], "validFormat": bool(re.match(r"^\d{6}$", fields["pincode"]))} if fields["pincode"] else None
    )
    if raw_pin:
        merged["pincode"] = raw_pin["value"]

    has_house_marker = bool(
        re.search(r"\d", merged["line1"])
        or re.search(r"\b(?:flat|house|plot|apt|door|villa|tower|block|no)\b|मकान|फ्लैट|வீடு|பிளாட்", merged["line1"], re.IGNORECASE)
    )
    if not merged["line1"] or not has_house_marker:
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": pending if (pending or {}).get("type") == "address_update" else {"type": "address_update", "params": {**merged, "line1": ""}},
            "status": "needs_input",
            "template": {"key": "ask_address", "params": {}},
            "timelineEvent": "address_requested",
        }

    if not merged["pincode"] or not re.match(r"^\d{6}$", merged["pincode"]):
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "address_update", "params": merged},
            "status": "needs_input",
            "template": {"key": "bad_pincode", "params": {}},
            "timelineEvent": "pincode_rejected",
            "timelineDetail": {"pincode": merged["pincode"] or None, "reason": "format"},
        }

    service = await check_pincode(merged["pincode"])
    if (service or {}).get("unverified"):
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "address_update", "params": merged},
            "status": "needs_input",
            "template": {"key": "write_failed", "params": {}},
            "timelineEvent": "pincode_verification_unavailable",
            "timelineDetail": {"pincode": merged["pincode"]},
        }
    if not (service or {}).get("serviceable"):
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "address_update", "params": {**merged, "pincode": ""}},
            "status": "needs_input",
            "template": {"key": "bad_pincode", "params": {}},
            "timelineEvent": "pincode_rejected",
            "timelineDetail": {"pincode": merged["pincode"], "reason": "not_serviceable"},
        }

    params = {"line1": merged["line1"], "landmark": merged["landmark"], "city": merged["city"], "pincode": merged["pincode"]}
    return {
        **_BASE_DECISION,
        "type": "propose",
        "pending": {"type": "address_update", "params": params},
        "status": "pending_confirm",
        "template": {"key": "address_confirm", "params": params},
        "timelineEvent": "action_proposed",
        "timelineDetail": {"action": "address_update", "pincode": merged["pincode"]},
    }


def _handle_reattempt(
    *,
    conv: dict[str, Any] | None,
    extraction: dict[str, Any] | None,
    pending: dict[str, Any] | None,
    today: str,
    lang: str,
) -> dict[str, Any]:
    ext = extraction or {}
    raw_date = ext.get("date")
    explicit_date = raw_date if isinstance(raw_date, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", raw_date) else None
    raw_offset = ext.get("day_offset")
    offset: int | None = int(raw_offset) if isinstance(raw_offset, (int, float)) else None
    text_date = parse_date_from_text(ext.get("rawText") or "", today)
    pp = (pending or {}).get("params") or {}
    chosen_date = explicit_date or text_date or (add_days(today, offset) if offset is not None else pp.get("date"))
    chosen_slot = _valid_slot(ext.get("slot")) or slot_from_text(ext.get("rawText") or "") or pp.get("slot")

    if not chosen_date:
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "reattempt", "params": {"slot": chosen_slot, "date": None}},
            "status": "needs_input",
            "template": {"key": "ask_slot", "params": {}},
            "timelineEvent": "slot_requested",
        }

    if not is_valid_reattempt_date(chosen_date, today):
        try:
            diff_days = (dt_date.fromisoformat(chosen_date) - dt_date.fromisoformat(today)).days
        except ValueError:
            diff_days = 0
        alt = nearest_valid_date(max(0, diff_days), today)
        alt_human = format_date_human(alt, lang)
        tmpl = (
            {"key": "date_invalid", "params": {"date": format_date_human(chosen_date, lang), "altDate": alt_human, "slot": _slot_label_safe(chosen_slot, lang)}}
            if chosen_slot
            else {"key": "date_invalid_no_slot", "params": {"date": format_date_human(chosen_date, lang), "altDate": alt_human}}
        )
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "reattempt", "params": {"date": alt, "slot": chosen_slot}},
            "status": "needs_input",
            "template": tmpl,
            "timelineEvent": "date_rejected",
            "timelineDetail": {"requested": chosen_date, "offered": alt},
        }

    if not chosen_slot:
        return {
            **_BASE_DECISION,
            "type": "ask",
            "pending": {"type": "reattempt", "params": {"date": chosen_date, "slot": None}},
            "status": "needs_input",
            "template": {"key": "clarify_slot", "params": {}},
            "timelineEvent": "slot_requested",
        }

    params = {"date": chosen_date, "slot": chosen_slot, "note": "Confirmed by customer on chat"}
    return {
        **_BASE_DECISION,
        "type": "propose",
        "pending": {"type": "reattempt", "params": params},
        "status": "pending_confirm",
        "template": {
            "key": "reattempt_confirm",
            "params": {"brand": (conv or {}).get("brand") or "Dellivery", "date": format_date_human(chosen_date, lang), "slot": _slot_label_safe(chosen_slot, lang)},
        },
        "timelineEvent": "action_proposed",
        "timelineDetail": {"action": "reattempt", "date": chosen_date, "slot": chosen_slot},
    }


async def decide(
    *,
    conv: dict[str, Any] | None,
    shipment: dict[str, Any] | None,
    ndr: dict[str, Any] | None,
    text: str,
    extraction: dict[str, Any] | None,
    lang: str,
    check_pincode: Callable[[str], Awaitable[dict[str, Any]]],
    today: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    today_ymd = today or ist_ymd()
    now_dt = now or datetime.now(timezone.utc)
    now_s = now_dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    pending = (conv or {}).get("pending_json")
    intent = (extraction or {}).get("intent") or "other"
    base = {
        "pending": None,
        "clearPending": False,
        "outcome": None,
        "status": None,
        "write": None,
        "template": None,
        "timelineEvent": None,
        "timelineDetail": None,
    }

    if looks_abusive(text) or intent == "abuse":
        return {**base, "type": "close", "clearPending": True, "outcome": {"action": "close_politely", "at": now_s}, "status": "closed", "template": {"key": "abuse_close", "params": {}}, "timelineEvent": "conversation_closed_abuse"}

    if is_stop_request(text) or intent == "opt_out":
        return {**base, "type": "execute", "outcome": {"action": "opt_out", "at": now_s}, "status": "opted_out", "write": {"action": "opt_out", "payload": {}}, "template": {"key": "opt_out_confirm", "params": {}}, "timelineEvent": "opt_out_requested", "timelineDetail": {"channel": "chat"}}

    if intent == "offtopic":
        return {**base, "type": "reply", "outcome": {"action": "redirect", "at": now_s}, "template": {"key": "redirect", "params": {"brand": (conv or {}).get("brand") or (ndr or {}).get("brand") or "Dellivery"}}, "timelineEvent": "offtopic_redirect"}

    if intent == "discount" or asks_for_promise(text):
        return {**base, "type": "reply", "outcome": {"action": "no_promise", "at": now_s}, "template": {"key": "no_promise", "params": {}}, "timelineEvent": "promise_refused"}

    if CARD_RE.search(str(text or "")) or CVV_RE.search(str(text or "")):
        return {**base, "type": "reply", "clearPending": True, "template": {"key": "fallback", "params": {}}, "timelineEvent": "payment_info_redacted"}

    if pending and _is_unambiguous_confirm(str(text or "").strip(), pending):
        return _confirm_pending(pending, now_dt)
    if pending and _DENY_RE.match(str(text or "").strip()):
        has_replacement = intent in {"reattempt", "address_update", "prepaid"} or bool(
            parse_date_from_text(text, today_ymd) or slot_from_text(text) or extract_pincode(text)
        )
        if not has_replacement:
            return {**base, "type": "reply", "clearPending": True, "template": {"key": "fallback", "params": {}}, "timelineEvent": "proposal_declined"}
        pending = None
    if intent == "confirm":
        if not pending or not _is_unambiguous_confirm(str(text or "").strip(), pending):
            return {**base, "type": "reply", "template": {"key": "fallback", "params": {}}}
        return _confirm_pending(pending, now_dt)
    if intent == "deny":
        return {**base, "type": "reply", "clearPending": True, "template": {"key": "fallback", "params": {}}, "timelineEvent": "proposal_declined"}

    if intent == "address_update":
        return await _handle_address(shipment=shipment, extraction=extraction, pending=pending, check_pincode=check_pincode)

    if intent == "reattempt":
        return _handle_reattempt(conv=conv, extraction=extraction, pending=pending, today=today_ymd, lang=lang)

    if intent == "prepaid":
        if str((shipment or {}).get("payment_mode") or "").upper().startswith("PREPAID"):
            return {**base, "type": "reply", "clearPending": True, "template": {"key": "ask_slot", "params": {}}, "timelineEvent": "already_prepaid"}
        return {**base, "type": "propose", "pending": {"type": "prepaid", "params": {}}, "status": "pending_confirm", "template": {"key": "prepaid_confirm", "params": {"brand": (conv or {}).get("brand") or (ndr or {}).get("brand") or "Dellivery"}}, "timelineEvent": "action_proposed", "timelineDetail": {"action": "prepaid"}}

    if intent == "rto":
        return {**base, "type": "propose", "pending": {"type": "rto", "params": {"reason": (extraction or {}).get("reason") or "Customer declined delivery"}}, "status": "pending_confirm", "template": {"key": "rto_confirm", "params": {"brand": (conv or {}).get("brand") or (ndr or {}).get("brand") or "Dellivery"}}, "timelineEvent": "action_proposed", "timelineDetail": {"action": "rto"}}

    return {**base, "type": "reply", "template": {"key": "fallback", "params": {}}}

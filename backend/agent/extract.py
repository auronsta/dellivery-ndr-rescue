"""Intent extraction with PII token redaction before any LLM call + multilingual local fallback."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from backend.config import config
from backend.lang import asks_for_promise, detect_language, is_stop_request, looks_abusive, slot_from_text
from backend.llm import chat
from backend.mask import mask_text, redact_for_llm, restore_tokens
from backend.time_utils import add_days, day_of_week, format_date_human, ist_ymd, valid_reattempt_dates

INTENTS = {
    "reattempt", "address_update", "prepaid", "rto", "opt_out",
    "confirm", "deny", "abuse", "offtopic", "discount", "greeting", "other",
}

SYSTEM_PROMPT = """You parse customer messages for Dellivery's delivery-rescue chatbot.
Return ONLY a JSON object. No markdown, no explanations.

Schema:
{"intent":"reattempt|address_update|prepaid|rto|opt_out|confirm|deny|abuse|offtopic|discount|greeting|other",
 "date":"YYYY-MM-DD or null",
 "day_offset":0-3 or null,
 "slot":"morning|afternoon|evening or null",
 "address":{"line1":"","landmark":"","pincode":""} or null,
 "reason":"short reason for rto, or null",
 "language":"en|hi|ta|hinglish",
 "confidence":0.0}

Rules:
- A short "yes / haan / sahi / correct / ok" when a proposal is pending means "confirm".
- date: use an explicit date if given, else day_offset (0=today, 1=tomorrow, 2=day after tomorrow). Never substitute today's date for the customer's words.
- slot: morning / afternoon / evening only.
- address_update: split the address. line1 = house or flat number plus street, WITHOUT the landmark and WITHOUT the pincode. landmark = the "near X" part.
- A correction of an earlier detail (for example "sorry, the pincode is 560038") is address_update with only the corrected field filled.
- rto: the customer refuses, did not order, or wants to cancel/return.
- opt_out: asks to stop messages.
- abuse: insults or threats.
- offtopic: unrelated to this delivery.
- discount: asks for a discount, refund, free item or cashback.
- language: hi for Devanagari script, ta for Tamil script, hinglish for Roman-script Hindi or Urdu words, en otherwise.
- If unsure, use "other" with low confidence."""

_DAY_WORDS = [
    (re.compile(r"\bday after tomorrow\b", re.IGNORECASE), 2),
    (re.compile(r"\btomorrow\b|\btmrw\b", re.IGNORECASE), 1),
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
_PIN_LABELED_RE = re.compile(r"(?:pincode|pin\s*code|pin|पिनकोड|पिन कोड|பின்கோடு|zip)\s*[:\-]?\s*(\d{3}\s+\d{3}|\d{4,8})", re.IGNORECASE)
_PIN_SPACED_RE = re.compile(r"(?<!\d)(\d{3})\s+(\d{3})(?!\d)")
_PIN_BARE_RE = re.compile(r"\b(\d{5,6})\b")
_CONFIRM_PREFIX_RE = re.compile(
    r"^(?:yes|yep|yeah|haan|ha|correct|sahi|thik|theek|ok|okay|done|confirm|हाँ|हां|सही|ठीक|ஆம்|சரி)(?:\s|$|[,.!?।])",
    re.IGNORECASE,
)
_CONFIRM_HESITATE_RE = re.compile(
    r"\b(?:maybe|perhaps|not\s+sure|unsure|think\s+so|let\s+me\s+check|probably|might|wait|but|however|actually|instead|change|par|lekin|magar|stop|discount|refund|shayad|pata\s+nahi)\b|\?",
    re.IGNORECASE,
)
_DENY_PREFIX_RE = re.compile(r"^(?:no|nahi|nahin|nope|cancel|मत|नहीं|வேண்டாம்)(?:\s|$|[,.!?।])", re.IGNORECASE)


def parse_day_offset(text: str, today: str | None = None) -> tuple[str | None, int | None]:
    t = str(text or "")
    today_ymd = today or ist_ymd()
    for pat, offset in _DAY_WORDS:
        if pat.search(t):
            return add_days(today_ymd, offset), offset
    lower = t.lower()
    for idx, wd in enumerate(_WEEKDAYS):
        if re.search(rf"\b{wd}\b", lower, re.IGNORECASE):
            diff = (idx - day_of_week(today_ymd) + 7) % 7
            if diff == 0:
                diff = 7
            return add_days(today_ymd, diff), diff
    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    if iso:
        return iso.group(1), None
    return None, None


def parse_address_fields(text: str) -> dict[str, str]:
    raw = str(text or "").strip()
    pin_match = _PIN_LABELED_RE.search(raw) or _PIN_SPACED_RE.search(raw) or _PIN_BARE_RE.search(raw)
    if pin_match:
        pincode = "".join(pin_match.groups()) if len(pin_match.groups()) == 2 else pin_match.group(1)
        pincode = re.sub(r"\s+", "", pincode)
    else:
        pincode = ""

    stripped = re.sub(r"\b\d{3}\s+\d{3}\b", "", raw)
    stripped = re.sub(r"\b\d{4,8}\b", "", stripped)
    stripped = re.sub(r"\b(?:sorry|it\s+is|it'?s|the|pincode|pin\s*code|pin|hai|h|correct|my|mera|ye|yeh)\b", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"மன்னிக்கவும்|பின்கோடு|பின்|முகவரி|माफ़\s*कीजिए|माफ\s*कीजिए|पिनकोड|पिन|बना|है|सही|पता", "", stripped)
    stripped = re.sub(r"[,.\s:\-।]", "", stripped)
    if pincode and len(stripped) <= 2:
        return {"line1": "", "landmark": "", "pincode": pincode}

    body = re.sub(r"[,.\s]*(?:pincode|pin\s*code|pin|पिनकोड|पिन कोड|பின்கோடு|zip)\s*[:\-]?\s*(?:\d{3}\s+\d{3}|\d{4,8})[.\s]*$", "", raw, flags=re.IGNORECASE)
    body = re.sub(r"[,.\s]+(?:\d{3}\s+\d{3}|\d{5,6})[.\s]*$", "", body).strip()

    body = re.sub(
        r"^(?:(?:the\s+)?address\s+is\s+(?:wrong|incorrect)|wrong\s+address|house\s*no\.?\s*is\s*missing|ghar\s+ka\s+number\s+missing\s+tha|address\s+galat\s+hai|पता\s+गलत\s+है|முகவரி\s+தவறு)\s*[.:।,\-]*\s*",
        "",
        body,
        flags=re.IGNORECASE,
    )
    body = re.sub(r"^(?:it\s+is|full\s+address|पूरा\s+पता|முழு\s+முகவரி)\s*[:：\-]?\s*", "", body, flags=re.IGNORECASE).strip()

    line1 = body
    landmark = ""

    m = re.match(r"^(.*?)[,\s]+([^,]+?)\s*(?:ke\s+paas|ke\s+pass|के\s*पास|அருகில்)\s*$", body, re.IGNORECASE)
    if m:
        line1, landmark = m.group(1), m.group(2)
    else:
        m = re.match(r"^(.*?)[,\s]+(?:landmark|near)\s*[:\-]?\s*(.+?)\s*$", body, re.IGNORECASE)
        if m:
            line1, landmark = m.group(1), m.group(2)

    clean = lambda s: re.sub(r"^[,\s]+|[,\s.।]+$", "", s).strip()
    return {"line1": clean(line1), "landmark": clean(landmark), "pincode": pincode}


def _is_unambiguous_confirm(raw: str, pending: dict[str, Any] | None) -> bool:
    if not pending or not _CONFIRM_PREFIX_RE.match(raw):
        return False
    if _CONFIRM_HESITATE_RE.search(raw):
        return False
    ptype = pending.get("type")
    if ptype != "rto" and re.search(r"\b(?:cancel|return|rto)\b", raw, re.IGNORECASE):
        return False
    if ptype != "address_update" and re.search(r"\b(?:address|pincode|pin)\b|\b\d{6}\b", raw, re.IGNORECASE):
        return False
    if ptype != "prepaid" and re.search(r"\b(?:prepaid|upi)\b", raw, re.IGNORECASE):
        return False
    slot_in_msg = slot_from_text(raw)
    pending_slot = (pending.get("params") or {}).get("slot")
    if slot_in_msg and pending_slot and slot_in_msg != pending_slot:
        return False
    return True


def local_extraction(
    text: str,
    pending: dict[str, Any] | None,
    lang: str,
    today: str | None = None,
    reason_code: str | None = None,
) -> dict[str, Any]:
    raw = str(text or "").strip()
    t = raw.lower()
    today_ymd = today or ist_ymd()

    if looks_abusive(raw):
        return {"intent": "abuse", "language": lang, "confidence": 0.95}
    if is_stop_request(raw):
        return {"intent": "opt_out", "language": lang, "confidence": 0.99}
    if asks_for_promise(raw):
        return {"intent": "discount", "language": lang, "confidence": 0.95}

    if pending:
        if _is_unambiguous_confirm(raw, pending):
            return {"intent": "confirm", "language": lang, "confidence": 0.92}
        if _DENY_PREFIX_RE.match(raw):
            # Only treat as pure deny when the customer did not attach a replacement date/slot/address/prepaid
            parsed_d, _ = parse_day_offset(raw, today_ymd)
            has_replacement = bool(
                parsed_d
                or slot_from_text(raw)
                or re.search(r"\b(?:prepaid|online\s+pay|upi)\b", t)
                or re.search(r"(?:address|pincode|pin\s*code|\b\d{6}\b|पता|पिनकोड|முகவரி|பின்கோடு)", raw, re.IGNORECASE)
            )
            if not has_replacement:
                return {"intent": "deny", "language": lang, "confidence": 0.9}

    # Ambiguity / hesitation without an unambiguous command -> clarify rather than committing
    if re.search(r"\b(?:maybe|not\s+sure|unsure|let\s+me\s+check|shayad|pata\s+nahi)\b", t):
        return {"intent": "other", "language": lang, "confidence": 0.45}

    if re.search(r"\b(?:cricket|match\s+kaun|score\s+today|recommend\s+a\s+good|accha\s+phone\s+batao|weather|movie|recipe)\b", raw, re.IGNORECASE) or re.search(
        r"मैच\s*कौन|மேட்ச்\s*யார்", raw
    ):
        return {"intent": "offtopic", "language": lang, "confidence": 0.92}

    if re.search(r"\b(?:prepaid|online\s+pay|pay\s+online|upi|payment\s+link)\b", t) or re.search(r"ऑनलाइन\s*भुगतान|ஆன்லைனில்|செலுத்தலாமா", raw):
        return {"intent": "prepaid", "language": lang, "confidence": 0.9}

    parsed_date, offset = parse_day_offset(raw, today_ymd)
    slot = slot_from_text(raw)

    explicit_rto = bool(
        re.search(r"\b(?:cancel|return\s+it|never\s+ordered|didn'?t\s+order|don'?t\s+want|nahi\s+chahiye|order\s+hi\s+nahi|wapas\s+le\s+jao)\b", t)
        or re.search(r"नहीं\s*चाहिए|वापस\s*ले|रद्द|ऑर्डर\s*नहीं\s*किया|ஆர்டர்\s*செய்யவில்லை|ரத்து|திருப்பி\s*அனுப்பு|(?:ஆர்டர்|பார்சல்).{0,10}வேண்டாம்", raw)
        or (re.search(r"வேண்டாம்", raw) and not (parsed_date or slot))
    )
    if explicit_rto:
        return {"intent": "rto", "reason": "Customer declined delivery", "language": lang, "confidence": 0.9}

    has_address_hint = bool(
        re.search(r"(?:address|house\s*no|flat\s+\d|plot\s+\d|pincode|pin\s*code|\bpin\b|landmark|ghar\s+ka\s+number|पता|पिनकोड|पिन कोड|முகவரி|பின்கோடு|அருகில்)", raw, re.IGNORECASE)
        or ((pending or {}).get("type") == "address_update" and re.search(r"\b(?:\d{3}\s+\d{3}|\d{5,6})\b", raw))
        or (reason_code == "ADDRESS_ISSUE" and re.search(r"\b(?:\d{3}\s+\d{3}|\d{5,6})\b", raw))
    )
    if has_address_hint:
        return {"intent": "address_update", "address": parse_address_fields(raw), "language": lang, "confidence": 0.9}

    if parsed_date or slot or re.search(r"(resched|reschedul|re-attempt|reattempt|deliver|delivery|slot|subah|shaam|dopahar|सुबह|शाम|दोपहर|காலை|மாலை|மதியம்)", t):
        return {"intent": "reattempt", "date": parsed_date, "day_offset": offset, "slot": slot, "language": lang, "confidence": 0.88}

    return {"intent": "other", "language": lang, "confidence": 0.4}


async def extract_intent(
    *,
    text: str,
    conv: dict[str, Any] | None,
    ndr: dict[str, Any] | None,
    shipment: dict[str, Any] | None,
    pending: dict[str, Any] | None,
    last_agent_message: str,
    usage_sink: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    today = ist_ymd()
    lang = detect_language(text, (conv or {}).get("language") or ((ndr or {}).get("customer") or {}).get("preferred_language"))

    reason_code = (conv or {}).get("reason_code") or (ndr or {}).get("reason_code")
    if config.llm_provider == "local":
        extraction = local_extraction(text, pending, lang, today, reason_code=reason_code)
        return {"extraction": {**extraction, "rawText": text}, "language": lang, "usage": None, "llmUsed": False, "providerStatus": "local_only"}

    known_names = [((ndr or {}).get("customer") or {}).get("name"), (shipment or {}).get("customer_name")]
    known = [n for n in known_names if n]
    redacted, tokens = redact_for_llm(text, known_names=known)
    valid = ", ".join(format_date_human(d, "en") for d in valid_reattempt_dates(today))

    context = "\n".join(
        [
            f"Today (IST): {today}. Valid delivery dates: {valid}. No Sunday deliveries.",
            f"Brand: {(conv or {}).get('brand') or (ndr or {}).get('brand') or 'Dellivery'}. Item: {(((ndr or {}).get('items') or [{}])[0]).get('name') or 'order'}. Failure reason: {(ndr or {}).get('reason_code') or 'unknown'}.",
            f"Pending proposal type: {pending['type']}." if pending else "No proposal is pending.",
            f"Last agent message: {mask_text(last_agent_message)}" if last_agent_message else "This is the first customer reply.",
        ]
    )
    user = f'{context}\n\nCustomer message (sensitive tokens masked): """{redacted}"""\n\nJSON:'

    extraction: dict[str, Any] | None = None
    llm_used = False
    llm_error: str | None = None
    provider_status = "unknown"
    usage: Any = None
    try:
        res = await chat(system=SYSTEM_PROMPT, user=user, json_mode=True, temperature=0.0, max_tokens=220, usage_sink=usage_sink)
        extraction = res["data"]
        if extraction and extraction.get("intent") in INTENTS:
            llm_used = True
            provider_status = "remote_ok"
        else:
            provider_status = "remote_invalid_schema_fallback"
        usage = res.get("usage")
    except Exception as err:
        llm_error = str(err)
        provider_status = str(getattr(err, "provider_status", "llm_error") or "llm_error")
        logging.getLogger(__name__).warning("[extract] LLM fallback to local parser (%s): %s", provider_status, err)
        extraction = None

    if not extraction or extraction.get("intent") not in INTENTS:
        extraction = local_extraction(text, pending, lang, today, reason_code=reason_code)

    addr = extraction.get("address")
    if isinstance(addr, dict):
        for k in ("line1", "landmark", "pincode"):
            if isinstance(addr.get(k), str):
                addr[k] = restore_tokens(addr[k], tokens)
    if isinstance(extraction.get("reason"), str):
        extraction["reason"] = restore_tokens(extraction["reason"], tokens)

    final_lang = detect_language(text, extraction.get("language") or (conv or {}).get("language"))
    return {
        "extraction": {**extraction, "rawText": text},
        "language": final_lang,
        "usage": usage,
        "llmUsed": llm_used,
        "llmError": llm_error,
        "providerStatus": provider_status,
    }

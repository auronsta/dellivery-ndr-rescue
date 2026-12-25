"""PII redaction and masking boundary before prompts, logs, or API serialization."""

from __future__ import annotations

import re

PHONE_RE = re.compile(r"(?<!\d)(\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5}|[6-9]\d{9})(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PINCODE_RE = re.compile(r"\b\d{6}\b")
HOUSE_NUM_RE = re.compile(
    r"\b((?:flat|house|plot|apt|apartment|door|room|h\.?\s*no\.?|no\.?)\s*[:#-]?\s*)([A-Za-z]?-?\d+[A-Za-z0-9/-]*)",
    re.IGNORECASE,
)
_ADDR_PREFIX_MASK_RE = re.compile(r"^\s*(?:flat|house|plot|no\.?|gali|sector)?\s*[\dA-Za-z/-]+[,\s]*", re.IGNORECASE)


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", str(phone))[-10:]
    if len(digits) < 10:
        return "••••••"
    return f"{digits[:2]}••••••{digits[-2:]}"


def mask_name(name: str | None) -> str | None:
    if not name:
        return None
    parts = str(name).strip().split()
    return " ".join(f"{part[0].upper()}." for part in parts if part)


def mask_address_line(line1: str | None) -> str | None:
    if not line1:
        return None
    return _ADDR_PREFIX_MASK_RE.sub("•••, ", str(line1), count=1)


def _replace_phone(match: re.Match[str]) -> str:
    prefix = match.group(1) or ""
    digits = re.sub(r"\D", "", match.group(2))
    return f"{prefix}{digits[:2]}••••••{digits[-2:]}"


def mask_text(text: str | None) -> str:
    if not text:
        return ""
    out = PHONE_RE.sub(_replace_phone, str(text))
    out = EMAIL_RE.sub("•••@•••", out)
    out = PINCODE_RE.sub("••••••", out)
    return out


def mask_contact_only(text: str | None) -> str:
    if not text:
        return ""
    out = PHONE_RE.sub(_replace_phone, str(text))
    out = EMAIL_RE.sub("•••@•••", out)
    return out


def redact_for_llm(
    text: str | None,
    *,
    known_names: list[str] | None = None,
    mask_house_numbers: bool = True,
) -> tuple[str, dict[str, str]]:
    tokens: dict[str, str] = {}
    counter = 0
    out = str(text or "")

    def sub_phone(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"{{{{PHONE_{counter}}}}}"
        tokens[tok] = re.sub(r"\D", "", m.group(2))
        return tok

    def sub_email(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"{{{{EMAIL_{counter}}}}}"
        tokens[tok] = m.group(0)
        return tok

    def sub_pin(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"{{{{PIN_{counter}}}}}"
        tokens[tok] = m.group(0)
        return tok

    def sub_unit(m: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        tok = f"{{{{UNIT_{counter}}}}}"
        tokens[tok] = m.group(2)
        return f"{m.group(1)}{tok}"

    out = PHONE_RE.sub(sub_phone, out)
    out = EMAIL_RE.sub(sub_email, out)
    out = PINCODE_RE.sub(sub_pin, out)
    if mask_house_numbers:
        out = HOUSE_NUM_RE.sub(sub_unit, out)

    for name in known_names or []:
        trimmed = str(name or "").strip()
        if len(trimmed) < 3:
            continue
        escaped = re.escape(trimmed)

        def sub_name(m: re.Match[str]) -> str:
            nonlocal counter
            counter += 1
            tok = f"{{{{NAME_{counter}}}}}"
            tokens[tok] = m.group(0)
            return tok

        out = re.sub(rf"\b{escaped}\b", sub_name, out, flags=re.IGNORECASE)

    return out, tokens


def restore_tokens(value: str | None, tokens: dict[str, str] | None) -> str | None:
    if value is None:
        return None
    out = str(value)
    for tok, raw in (tokens or {}).items():
        out = out.replace(tok, raw)
    return out

"""Security guards: operator Bearer auth, CSRF/Origin validation, HMAC chat tokens, rate limits, brand scoping."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse

from backend.config import config
from backend.db import meta_get, meta_set

MAX_CUSTOMER_MESSAGE_LEN = 2000
INBOUND_RATE_LIMIT = 20
INBOUND_RATE_WINDOW_SEC = 60.0

_CONTROL_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F\u200B-\u200F\u202A-\u202E\u2060\uFEFF]")
_UNICODE_WS_RE = re.compile(r"[\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]")
_DSN_SECRET_RE = re.compile(r"(?:postgresql(?:\+\w+)?|postgres|redis|https?)://[^\s:@]+:[^\s@]+@[^\s\"']+", re.IGNORECASE)
_TOKEN_RE = re.compile(r"\b(?:gsk_[A-Za-z0-9_]+|sk-[A-Za-z0-9_\-]{10,}|Bearer\s+[A-Za-z0-9._\-]{6,})", re.IGNORECASE)
_EMAIL_ERR_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_ERR_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
_CARD_ERR_RE = re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3}\d{1,7}(?!\d)")
_rate_buckets: dict[str, list[float]] = {}


def sanitize_error_text(message: str | None) -> str:
    txt = str(message or "")
    txt = _DSN_SECRET_RE.sub("[REDACTED_URI]", txt)
    txt = _TOKEN_RE.sub("[REDACTED_TOKEN]", txt)
    txt = _EMAIL_ERR_RE.sub("[REDACTED_EMAIL]", txt)
    txt = _CARD_ERR_RE.sub("[REDACTED_CARD]", txt)
    txt = _PHONE_ERR_RE.sub("[REDACTED_PHONE]", txt)
    return txt


def api_json(data: Any, status_code: int = 200, extra_headers: dict[str, str] | None = None) -> JSONResponse:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **(extra_headers or {})}
    return JSONResponse(content=data, status_code=status_code, headers=headers)


def error_response(message: str, status_code: int = 400, extra: dict[str, Any] | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"message": sanitize_error_text(message)}}
    if extra:
        body.update(extra)
    return api_json(body, status_code=status_code)


def require_ops_auth(req: Request, *, strict: bool = False) -> JSONResponse | None:
    if not config.ops_api_token:
        if strict:
            return error_response("Unauthorized: OPS_API_TOKEN must be configured for raw PII access", 401)
        return None
    auth = req.headers.get("authorization") or ""
    bearer = auth[7:].strip() if auth.startswith("Bearer ") else ""
    token = bearer or (req.headers.get("x-ops-token") or "").strip()
    if not token:
        return error_response("Unauthorized", 401)
    a = hashlib.sha256(token.encode("utf-8")).digest()
    b = hashlib.sha256(config.ops_api_token.encode("utf-8")).digest()
    if not hmac.compare_digest(a, b):
        return error_response("Unauthorized", 401)
    return None


def verify_mutation_csrf(req: Request, *, require_json: bool = True) -> JSONResponse | None:
    sec_fetch = (req.headers.get("sec-fetch-site") or "").lower()
    if sec_fetch == "cross-site":
        return error_response("Forbidden: cross-site request rejected", 403)
    origin = req.headers.get("origin")
    if origin:
        fwd_host = (req.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
        host = (req.headers.get("host") or "").split(",")[0].strip().lower()
        allowed_hosts = {h for h in (fwd_host, host) if h}
        try:
            parsed = urlparse(origin)
            origin_host = (parsed.netloc or "").lower()
            if allowed_hosts and origin_host not in allowed_hosts:
                return error_response("Forbidden: origin mismatch", 403)
            if not origin_host:
                return error_response("Forbidden: invalid origin", 403)
        except Exception:
            return error_response("Forbidden: invalid origin", 403)
    if require_json:
        ct = (req.headers.get("content-type") or "").lower()
        if "application/json" not in ct:
            return error_response("Content-Type application/json is required", 415)
    return None


def _get_chat_hmac_secret() -> str:
    if config.session_secret:
        return config.session_secret
    if config.ops_api_token:
        return config.ops_api_token
    stored = meta_get("chat_hmac_secret")
    if not stored:
        stored = secrets.token_hex(32)
        meta_set("chat_hmac_secret", stored)
    return stored


def chat_token_for(conversation_id: str) -> str:
    secret = _get_chat_hmac_secret().encode("utf-8")
    return hmac.new(secret, str(conversation_id or "").encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def verify_chat_token(req: Request, conversation_id: str) -> JSONResponse | None:
    presented = str(req.query_params.get("t") or req.headers.get("x-chat-token") or "").strip()
    expected = chat_token_for(conversation_id)
    if not presented or len(presented) != len(expected):
        return error_response("Forbidden: valid customer chat token is required", 403)
    if not hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8")):
        return error_response("Forbidden: invalid customer chat token", 403)
    return None


def check_brand_access(brand: str | None) -> JSONResponse | None:
    allowed = config.ops_allowed_brands
    if not allowed:
        return None
    target = str(brand or "").strip().lower()
    if not target or not any(b.lower() == target for b in allowed):
        return error_response("Forbidden: brand outside operator scope", 403)
    return None


def sanitize_customer_message(raw: Any) -> tuple[str | None, JSONResponse | None]:
    if raw is None:
        return None, error_response("text is required", 400)
    if not isinstance(raw, str):
        return None, error_response("text must be a string", 400)
    cleaned = _UNICODE_WS_RE.sub(" ", _CONTROL_RE.sub("", raw))
    if not cleaned.strip():
        return None, error_response("text is required", 400)
    if len(cleaned) > MAX_CUSTOMER_MESSAGE_LEN:
        return None, error_response(f"Message exceeds {MAX_CUSTOMER_MESSAGE_LEN} character limit", 400)
    return cleaned.strip(), None


def check_inbound_rate_limit(
    req: Request,
    scope_key: str,
    *,
    limit: int = INBOUND_RATE_LIMIT,
    window_sec: float = INBOUND_RATE_WINDOW_SEC,
) -> JSONResponse | None:
    fwd = (req.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_host = req.client.host if req.client else ""
    ip = fwd or req.headers.get("x-real-ip") or client_host or "local"
    key = f"{ip}:{scope_key}"
    now = time.monotonic()
    hits = [ts for ts in _rate_buckets.get(key, []) if now - ts < window_sec]
    if len(hits) >= limit:
        oldest = hits[0] if hits else now
        retry_after = max(1, int(-(-(window_sec - (now - oldest)) // 1)))
        _rate_buckets[key] = hits
        return api_json(
            {"error": {"message": "Too many messages, please slow down", "retry_after": retry_after}},
            status_code=429,
            extra_headers={"Retry-After": str(retry_after)},
        )
    hits.append(now)
    _rate_buckets[key] = hits
    return None


def reset_rate_limits() -> None:
    _rate_buckets.clear()

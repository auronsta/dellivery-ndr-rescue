"""Resilient Dellivery TMS API client with rate limiting, retries, backoff, pagination, and idempotency."""

from __future__ import annotations

import asyncio
import json
import random
from email.utils import parsedate_to_datetime
from typing import Any, Awaitable, Callable
from urllib.parse import quote, urlencode

import httpx

from backend.tms.rate_limit import RateLimiter, global_limiter

DEFAULT_BACKOFF_MS = [250, 600, 1400, 3000, 6000]


class TmsError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "TMS_ERROR",
        retryable: bool = False,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.retryable = retryable
        self.body = body


def _jitter(ms: int) -> int:
    return ms + random.randint(0, min(250, ms))


def _parse_retry_after_ms(headers: httpx.Headers | dict[str, str], body: Any) -> int:
    max_ms = 60000
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw:
        try:
            return min(max_ms, max(0, int(float(raw) * 1000)))
        except ValueError:
            try:
                dt = parsedate_to_datetime(raw)
                return min(max_ms, max(0, int((dt.timestamp() - __import__("time").time()) * 1000)))
            except Exception:
                pass
    if isinstance(body, dict) and body.get("retry_after") is not None:
        try:
            return min(max_ms, max(0, int(float(body["retry_after"]) * 1000)))
        except (TypeError, ValueError):
            pass
    return 1000


class TmsClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        limiter: RateLimiter | None = None,
        timeout_ms: int = 15000,
        max_attempts: int = 6,
        http_sender: Callable[[str, str, dict[str, str], Any], Awaitable[tuple[int, dict[str, str], str]]] | None = None,
        logger: Any = None,
    ) -> None:
        if not base_url:
            raise ValueError("TMS base URL is required")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.limiter = limiter or global_limiter
        self.timeout_ms = timeout_ms
        self.max_attempts = max_attempts
        self.http_sender = http_sender
        self.logger = logger

    async def _send_http(
        self, method: str, url: str, headers: dict[str, str], body: Any
    ) -> tuple[int, dict[str, str], str]:
        if self.http_sender is not None:
            return await self.http_sender(method, url, headers, body)
        async with httpx.AsyncClient(timeout=self.timeout_ms / 1000.0) as client:
            res = await client.request(method, url, headers=headers, json=body if body is not None else None)
            return res.status_code, dict(res.headers), res.text

    async def request(
        self,
        path: str,
        *,
        method: str = "GET",
        body: Any = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
        attempt: int = 1,
    ) -> Any:
        if not self.api_key:
            raise TmsError("Missing TMS API key", code="NO_KEY")
        await self.limiter.acquire(self.api_key)

        url = f"{self.base_url}{path}"
        req_headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            **(headers or {}),
        }
        if idempotency_key:
            req_headers["Idempotency-Key"] = idempotency_key

        try:
            status, res_headers, text = await self._send_http(method, url, req_headers, body)
        except Exception as err:
            if attempt < self.max_attempts:
                wait = _jitter(DEFAULT_BACKOFF_MS[min(attempt - 1, len(DEFAULT_BACKOFF_MS) - 1)])
                await asyncio.sleep(wait / 1000.0)
                return await self.request(
                    path, method=method, body=body, headers=headers, idempotency_key=idempotency_key, attempt=attempt + 1
                )
            raise TmsError(f"TMS unreachable: {type(err).__name__}", code="NETWORK", retryable=True) from err

        parsed = None
        parse_ok = True
        if text and text.strip():
            try:
                parsed = json.loads(text)
            except Exception:
                parsed = None
                parse_ok = False

        if status == 429:
            if attempt < self.max_attempts:
                wait = _parse_retry_after_ms(res_headers, parsed)
                await asyncio.sleep((wait + random.randint(0, 199)) / 1000.0)
                return await self.request(
                    path, method=method, body=body, headers=headers, idempotency_key=idempotency_key, attempt=attempt + 1
                )
            raise TmsError("TMS rate limit exceeded", status=429, code="RATE_LIMITED", retryable=True, body=parsed)

        if status == 408 or status >= 500:
            if attempt < self.max_attempts:
                wait = _jitter(DEFAULT_BACKOFF_MS[min(attempt - 1, len(DEFAULT_BACKOFF_MS) - 1)])
                await asyncio.sleep(wait / 1000.0)
                return await self.request(
                    path, method=method, body=body, headers=headers, idempotency_key=idempotency_key, attempt=attempt + 1
                )
            err_obj = (parsed.get("error") if isinstance(parsed, dict) else {}) or {}
            code = err_obj.get("code", "UPSTREAM") if isinstance(err_obj, dict) else "UPSTREAM"
            raise TmsError(f"TMS {status}", status=status, code=code, retryable=True, body=parsed)

        if status >= 400:
            err_obj = (parsed.get("error") if isinstance(parsed, dict) else {}) or {}
            code = (err_obj.get("code") if isinstance(err_obj, dict) else None) or f"HTTP_{status}"
            message = (err_obj.get("message") if isinstance(err_obj, dict) else None) or f"TMS {status}"
            raise TmsError(message, status=status, code=code, retryable=False, body=parsed)

        if text.strip() and not parse_ok:
            if attempt < self.max_attempts:
                wait = _jitter(DEFAULT_BACKOFF_MS[min(attempt - 1, len(DEFAULT_BACKOFF_MS) - 1)])
                await asyncio.sleep(wait / 1000.0)
                return await self.request(
                    path, method=method, body=body, headers=headers, idempotency_key=idempotency_key, attempt=attempt + 1
                )
            raise TmsError("Malformed JSON response from TMS", status=status, code="MALFORMED_RESPONSE", retryable=True)

        return parsed

    @staticmethod
    async def create_tenant(*, base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net", name: str = "Dellivery NDR Rescue") -> dict[str, Any]:
        last_res = None
        last_parsed: Any = {}
        for attempt in range(1, 4):
            async with httpx.AsyncClient(timeout=15.0) as client:
                res = await client.post(
                    f"{base_url.rstrip('/')}/v1/sandbox/tenants",
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json={"name": name},
                )
            last_res = res
            try:
                last_parsed = res.json() if res.text else {}
            except Exception:
                last_parsed = {}
            if res.is_success and isinstance(last_parsed, dict) and last_parsed.get("api_key"):
                return last_parsed
            if res.status_code >= 500 and attempt < 3:
                await asyncio.sleep(0.5 * attempt)
                continue
            break
        status = last_res.status_code if last_res is not None else 0
        raise TmsError(f"Tenant creation failed ({status})", status=status, code="TENANT_ERROR", retryable=status >= 500, body=last_parsed)

    async def get_ndr_page(
        self, *, page: int = 1, per_page: int = 50, status: str | None = "open", awb: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, str] = {"page": str(page), "per_page": str(per_page)}
        if status:
            params["status"] = status
        if awb:
            params["awb"] = awb
        return await self.request(f"/v1/ndr?{urlencode(params)}")

    async def get_all_ndrs(self, *, status: str = "open", per_page: int = 50, max_pages: int = 200) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page: int | None = 1
        seen_pages: set[int] = set()
        steps = 0
        while page is not None and page not in seen_pages and page <= max_pages and steps < max_pages:
            seen_pages.add(page)
            steps += 1
            try:
                data = await self.get_ndr_page(page=page, per_page=per_page, status=status)
            except TmsError as err:
                # Expired pagination cursor on later pages stops cleanly without dropping already fetched pages
                if page > 1 and err.status in (404, 410):
                    break
                raise
            rows = data.get("data") if isinstance(data, dict) else None
            if isinstance(rows, list):
                out.extend(r for r in rows if isinstance(r, dict))
            nxt = data.get("next_page") if isinstance(data, dict) else None
            page = int(nxt) if isinstance(nxt, int) or (isinstance(nxt, str) and nxt.isdigit()) else None
        return out

    async def get_ndr_by_awb(self, awb: str) -> dict[str, Any] | None:
        data = await self.get_ndr_page(page=1, per_page=50, status=None, awb=awb)
        rows = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), list) else []
        matches = sorted(
            [r for r in rows if isinstance(r, dict) and r.get("awb") == awb],
            key=lambda r: str(r.get("attempted_at") or ""),
            reverse=True,
        )
        if matches:
            return matches[0]
        if not rows:
            snap = await self.get_shipment(awb)
            if isinstance(snap, dict) and snap.get("awb"):
                return {
                    "awb": awb,
                    "brand": snap.get("brand"),
                    "reason_code": None,
                    "customer": {},
                    "address": snap.get("address") if isinstance(snap.get("address"), dict) else {},
                    "payment_mode": snap.get("payment_mode"),
                    "cod_amount": snap.get("cod_amount"),
                }
        return None

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        return await self.request(f"/v1/shipments/{quote(awb, safe='')}")

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        return await self.request(f"/v1/pincodes/{quote(str(pincode), safe='')}")

    @staticmethod
    def _require_key(idempotency_key: str | None, action: str) -> None:
        if not idempotency_key:
            raise TmsError(f"Idempotency-Key is required for {action}", code="MISSING_IDEMPOTENCY_KEY")

    async def reattempt(self, awb: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._require_key(idempotency_key, "reattempt")
        return await self.request(
            f"/v1/shipments/{quote(awb, safe='')}/reattempt",
            method="POST",
            body={"date": payload.get("date"), "slot": payload.get("slot"), "note": payload.get("note")},
            idempotency_key=idempotency_key,
        )

    async def update_address(self, awb: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._require_key(idempotency_key, "address_update")
        return await self.request(
            f"/v1/shipments/{quote(awb, safe='')}/address",
            method="POST",
            body={
                "line1": payload.get("line1"),
                "landmark": payload.get("landmark"),
                "city": payload.get("city"),
                "pincode": payload.get("pincode"),
            },
            idempotency_key=idempotency_key,
        )

    async def set_prepaid(self, awb: str, idempotency_key: str) -> dict[str, Any]:
        self._require_key(idempotency_key, "prepaid")
        return await self.request(
            f"/v1/shipments/{quote(awb, safe='')}/payment-mode",
            method="POST",
            body={"mode": "prepaid"},
            idempotency_key=idempotency_key,
        )

    async def confirm_rto(self, awb: str, reason: str, idempotency_key: str) -> dict[str, Any]:
        self._require_key(idempotency_key, "rto")
        return await self.request(
            f"/v1/shipments/{quote(awb, safe='')}/rto",
            method="POST",
            body={"reason": reason},
            idempotency_key=idempotency_key,
        )

    async def opt_out(self, awb: str, idempotency_key: str) -> dict[str, Any]:
        self._require_key(idempotency_key, "opt_out")
        return await self.request(
            f"/v1/shipments/{quote(awb, safe='')}/opt-out",
            method="POST",
            body={},
            idempotency_key=idempotency_key,
        )

    async def create_sandbox_ndr(self, *, reason_code: str, language: str = "en", customer_name: str = "Test") -> dict[str, Any]:
        return await self.request(
            "/v1/sandbox/ndr",
            method="POST",
            body={"reason_code": reason_code, "language": language, "customer_name": customer_name},
        )

    async def register_webhook(self, url: str) -> dict[str, Any]:
        return await self.request("/v1/webhooks", method="POST", body={"url": url})

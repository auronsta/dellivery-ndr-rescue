"""OpenAI-compatible async LLM client with semaphore concurrency control and cost accounting."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import httpx

from backend.config import config

_semaphores: dict[int, asyncio.Semaphore] = {}


def _get_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    key = id(loop)
    sem = _semaphores.get(key)
    if sem is None:
        sem = asyncio.Semaphore(max(1, config.llm_max_concurrency))
        _semaphores[key] = sem
    return sem


class LlmError(Exception):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status_code: int | None = None,
        provider_status: str = "error",
        attempts: int = 0,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.provider_status = provider_status
        self.attempts = attempts
        self.cause = cause


def _parse_retry_after(headers: dict[str, Any] | None) -> float | None:
    if not headers:
        return None
    raw = None
    for k, v in headers.items():
        if str(k).lower() == "retry-after":
            raw = str(v).strip()
            break
    if not raw:
        return None
    try:
        secs = float(raw)
        return max(0.0, min(25.0, secs))
    except ValueError:
        try:
            dt = parsedate_to_datetime(raw)
            delay = dt.timestamp() - time.time()
            return max(0.0, min(25.0, delay))
        except Exception:
            return None


def _provider_status_for_http(status: int) -> str:
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth_error"
    if status >= 500:
        return "upstream_error"
    return "http_error"


def extract_json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    trimmed = str(text).strip()
    try:
        val = json.loads(trimmed)
        if isinstance(val, dict):
            return val
    except Exception:
        pass
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", trimmed, re.IGNORECASE)
    if fenced:
        try:
            val = json.loads(fenced.group(1).strip())
            if isinstance(val, dict):
                return val
        except Exception:
            pass
    start = trimmed.find("{")
    end = trimmed.rfind("}")
    if start >= 0 and end > start:
        try:
            val = json.loads(trimmed[start : end + 1])
            if isinstance(val, dict):
                return val
        except Exception:
            pass
    return None


async def _call_openai(
    *,
    system: str,
    user: str,
    json_mode: bool,
    temperature: float,
    max_tokens: int,
    use_json_mode: bool,
) -> tuple[int, dict[str, str], dict[str, Any] | None]:
    payload: dict[str, Any] = {
        "model": config.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode and use_json_mode:
        payload["response_format"] = {"type": "json_object"}

    timeout = httpx.Timeout(config.llm_timeout_ms / 1000.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        res = await client.post(
            f"{config.llm_base_url}/chat/completions",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {config.llm_api_key}",
            },
            json=payload,
        )
    try:
        body = res.json() if res.text else None
    except Exception:
        body = None
    return res.status_code, dict(getattr(res, "headers", None) or {}), body


async def chat(
    *,
    system: str,
    user: str,
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 500,
    usage_sink: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if config.llm_provider == "local":
        raise LlmError("LLM_PROVIDER=local skips remote LLM calls", provider_status="local_only")
    if not config.llm_base_url or not config.llm_api_key:
        raise LlmError("LLM_BASE_URL and LLM_API_KEY are required for LLM_PROVIDER=openai", provider_status="missing_credentials")

    async with _get_semaphore():
        started = time.monotonic()
        use_json_mode = json_mode
        status = 0
        headers: dict[str, str] = {}
        body: dict[str, Any] | None = None
        max_attempts = 4
        backoff_schedule = (0.8, 2.0, 4.5)
        attempts_made = 0

        for attempt in range(1, max_attempts + 1):
            attempts_made = attempt
            try:
                raw_resp = await _call_openai(
                    system=system,
                    user=user,
                    json_mode=json_mode,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    use_json_mode=use_json_mode,
                )
                if len(raw_resp) == 3:
                    status, headers, body = raw_resp
                else:
                    status, body = raw_resp
                    headers = {}
            except Exception as err:
                if attempt < max_attempts:
                    delay = backoff_schedule[min(attempt - 1, len(backoff_schedule) - 1)] + random.uniform(0.05, 0.35)
                    await asyncio.sleep(delay)
                    continue
                raise LlmError(
                    f"LLM network error: {err}",
                    retryable=True,
                    provider_status="network_error",
                    attempts=attempts_made,
                    cause=err,
                ) from err

            if status == 400 and use_json_mode:
                use_json_mode = False
                continue
            if (status == 429 or status >= 500) and attempt < max_attempts:
                should_retry_hdr = next(
                    (str(v).strip().lower() for k, v in headers.items() if str(k).lower() == "x-should-retry"),
                    None,
                )
                if should_retry_hdr == "false":
                    break
                ra = _parse_retry_after(headers)
                if ra is not None and ra > 15.0:
                    # Daily RPD or long cooldown window — fail fast so fallback preserves response SLA
                    break
                base_delay = backoff_schedule[min(attempt - 1, len(backoff_schedule) - 1)]
                delay = (ra if ra is not None else base_delay) + random.uniform(0.05, 0.35)
                await asyncio.sleep(delay)
                continue
            break

        if not (200 <= status < 300):
            raise LlmError(
                f"LLM HTTP {status}",
                retryable=(status == 429 or status >= 500),
                status_code=status,
                provider_status=_provider_status_for_http(status),
                attempts=attempts_made,
            )

        content = (((body or {}).get("choices") or [{}])[0].get("message") or {}).get("content")
        usage = (body or {}).get("usage")
        if content is None:
            raise LlmError("LLM returned an empty response", retryable=True, provider_status="empty_response", attempts=attempts_made)

        prompt_tokens = int((usage or {}).get("prompt_tokens") or 0)
        completion_tokens = int((usage or {}).get("completion_tokens") or 0)
        cost_paise = ((prompt_tokens + completion_tokens) / 1_000_000) * config.llm_inr_per_mtok * 100.0
        if usage_sink:
            usage_sink(
                {
                    "promptTokens": prompt_tokens,
                    "completionTokens": completion_tokens,
                    "costPaise": cost_paise,
                    "latencyMs": int((time.monotonic() - started) * 1000),
                }
            )

        if json_mode:
            parsed = extract_json(content)
            if not parsed:
                raise LlmError("LLM returned invalid JSON", retryable=True, provider_status="invalid_json", attempts=attempts_made)
            return {"data": parsed, "content": content, "usage": usage, "provider_status": "remote_ok", "attempts": attempts_made}
        return {"content": content, "usage": usage, "provider_status": "remote_ok", "attempts": attempts_made}

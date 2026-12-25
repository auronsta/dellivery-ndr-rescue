"""OpenAI-compatible async LLM client with semaphore concurrency control and cost accounting."""

from __future__ import annotations

import asyncio
import json
import re
import time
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
    def __init__(self, message: str, *, retryable: bool = False, cause: Exception | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.cause = cause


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
) -> tuple[int, dict[str, Any] | None]:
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
    return res.status_code, body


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
        raise LlmError("LLM_PROVIDER=local skips remote LLM calls")
    if not config.llm_base_url or not config.llm_api_key:
        raise LlmError("LLM_BASE_URL and LLM_API_KEY are required for LLM_PROVIDER=openai")

    async with _get_semaphore():
        started = time.monotonic()
        use_json_mode = json_mode
        status = 0
        body: dict[str, Any] | None = None

        for attempt in range(1, 3):
            try:
                status, body = await _call_openai(
                    system=system,
                    user=user,
                    json_mode=json_mode,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    use_json_mode=use_json_mode,
                )
            except Exception as err:
                if attempt < 2:
                    await asyncio.sleep(0.4)
                    continue
                raise LlmError(f"LLM network error: {err}", retryable=True, cause=err) from err

            if status == 400 and use_json_mode:
                use_json_mode = False
                continue
            if (status == 429 or status >= 500) and attempt < 2:
                await asyncio.sleep(0.5)
                continue
            break

        if not (200 <= status < 300):
            raise LlmError(f"LLM HTTP {status}", retryable=status >= 500)

        content = (((body or {}).get("choices") or [{}])[0].get("message") or {}).get("content")
        usage = (body or {}).get("usage")
        if content is None:
            raise LlmError("LLM returned an empty response")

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
                raise LlmError("LLM returned invalid JSON", retryable=True)
            return {"data": parsed, "content": content, "usage": usage}
        return {"content": content, "usage": usage}

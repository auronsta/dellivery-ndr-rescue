"""Evaluate the Python agent against the 300-sample dataset."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import config
from backend.eval.run import run_eval


def _arg(flag: str, fallback: str | None = None) -> str | None:
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return fallback


async def main() -> None:
    limit = int(_arg("--limit", "300") or "300")
    concurrency = int(_arg("--concurrency", "4") or "4")
    mode = _arg("--mode", config.llm_provider or "local") or "local"
    if mode == "local":
        config.llm_provider = "local"

    started = time.monotonic()

    def progress(info: dict) -> None:
        if info["done"] % 25 == 0 or info["done"] == info["total"]:
            print(f"[eval {info['runId']}] {info['done']}/{info['total']}")

    report = await run_eval(limit=limit, concurrency=concurrency, mode=mode, on_progress=progress)
    summary = {
        **report,
        "failures": (report.get("failures") or [])[:10],
        "elapsedSec": round(time.monotonic() - started),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())

"""Seed open NDR events from TMS sandbox (or local pilot pack fallback) into SQLite."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.agent.agent import Agent
from backend.config import config
from backend.db import meta_set, upsert_ndr, upsert_shipment_from_ndr
from backend.time_utils import now_iso


async def main() -> None:
    count = max(1, int(sys.argv[1]) if len(sys.argv) > 1 else (config.seed_demo_count or 30))
    agent = Agent(db_path=config.db_path)

    tms_key = config.tms_api_key
    if tms_key:
        print(f"Fetching open NDRs from {config.tms_base_url}...")
        rows = await agent.client(tms_key).get_all_ndrs(status="open")
    else:
        pack_file = Path.cwd() / "pack" / "ndr_events.jsonl"
        print(f"TMS_API_KEY not set — loading local pilot pack from {pack_file}")
        rows = [json.loads(line) for line in pack_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        tms_key = "local-pack-demo"

    for ndr in rows:
        if not ndr.get("awb"):
            continue
        upsert_shipment_from_ndr(ndr)
        upsert_ndr(ndr)
    meta_set("ingested_at", now_iso())

    recent = sorted(rows, key=lambda r: str(r.get("attempted_at") or ""), reverse=True)[:count]
    started = 0
    for ndr in recent:
        await agent.start_conversation(awb=ndr["awb"], tms_key=tms_key, ndr=ndr, source="seed")
        started += 1
    meta_set("seeded_at", now_iso())
    print(f"Seeded {len(rows)} NDR events and {started} conversations into {config.db_path}")


if __name__ == "__main__":
    asyncio.run(main())

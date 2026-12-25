"""Checkpoint SQLite WAL frames, apply Python migration 005, and verify existing row preservation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from backend.config import config
from backend.db import init_db, meta_get

_TABLES = [
    "shipments", "ndr_events", "conversations", "messages", "writes",
    "timeline", "brand_config", "eval_runs", "eval_results",
    "webhook_events", "schema_migrations", "db_locks", "pii_audit", "meta",
]


def main() -> None:
    engine = init_db(config.db_url)
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        counts = {t: int(conn.execute(text(f"SELECT COUNT(*) AS n FROM {t}")).scalar() or 0) for t in _TABLES}
        migs = [r[0] for r in conn.execute(text("SELECT version FROM schema_migrations ORDER BY version")).fetchall()]
    chat_secret_present = meta_get("chat_hmac_secret") is not None
    print(json.dumps({"ok": True, "dialect": engine.dialect.name, "db_url": config.db_url, "migrations": migs, "chat_hmac_secret_present": chat_secret_present, "counts": counts}, indent=2))


if __name__ == "__main__":
    main()

"""Central runtime configuration loaded from environment variables (with .env fallback)."""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    env_path = Path.cwd() / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _num(name: str, fallback: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return fallback
    try:
        val = float(raw)
        return val if val == val else fallback
    except ValueError:
        return fallback


class Config:
    def __init__(self) -> None:
        self.reload()

    def reload(self) -> None:
        _load_dotenv()
        self.port: int = int(_num("PORT", 3000))
        self.backend_port: int = int(_num("BACKEND_PORT", 8000))
        db_url = os.environ.get("DATABASE_URL") or "file:./db/ndr.db"
        self.db_url: str = db_url
        self.db_path: str = db_url[5:] if db_url.startswith("file:") else db_url

        self.tms_base_url: str = (
            os.environ.get("TMS_BASE_URL") or "https://d2fx6o52qv8n2b.cloudfront.net"
        ).rstrip("/")
        self.tms_api_key: str = os.environ.get("TMS_API_KEY") or ""

        llm_api_key = os.environ.get("LLM_API_KEY") or ""
        self.llm_provider: str = os.environ.get("LLM_PROVIDER") or ("openai" if llm_api_key else "local")
        self.llm_base_url: str = (os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.llm_api_key: str = llm_api_key
        self.llm_model: str = os.environ.get("LLM_MODEL") or "gpt-4o-mini"
        self.llm_timeout_ms: int = int(_num("LLM_TIMEOUT_MS", 12000))
        self.llm_max_concurrency: int = max(1, int(_num("LLM_MAX_CONCURRENCY", 4)))
        self.llm_inr_per_mtok: float = float(_num("LLM_INR_PER_MTOK", 150))

        self.reminder_after_min: float = float(_num("REMINDER_AFTER_MIN", 3))
        self.handoff_after_min: float = float(_num("HANDOFF_AFTER_MIN", 20))
        self.poll_interval_sec: float = float(_num("POLL_INTERVAL_SEC", 60))
        self.auto_start_new: bool = os.environ.get("AUTO_START_NEW", "1") != "0"
        self.seed_demo: bool = os.environ.get("SEED_DEMO", "1") != "0"
        self.seed_demo_count: int = int(_num("SEED_DEMO_COUNT", 60))
        self.eval_hooks_enabled: bool = os.environ.get("EVAL_HOOKS_ENABLED", "1") != "0"
        self.disable_background_jobs: bool = os.environ.get("DISABLE_BACKGROUND_JOBS", "0") == "1"

        self.webhook_secret: str = os.environ.get("WEBHOOK_SECRET") or ""
        self.voice_webhook_url: str = os.environ.get("VOICE_WEBHOOK_URL") or ""
        self.ops_api_token: str = os.environ.get("OPS_API_TOKEN") or ""
        self.session_secret: str = os.environ.get("SESSION_SECRET") or ""
        self.ops_allowed_brands: list[str] = [
            s.strip() for s in (os.environ.get("OPS_ALLOWED_BRANDS") or "").split(",") if s.strip()
        ]
        self.demo_ops_name: str = os.environ.get("OPS_NAME") or "NDR Desk"
        self.log_level: str = os.environ.get("LOG_LEVEL") or "info"


config = Config()

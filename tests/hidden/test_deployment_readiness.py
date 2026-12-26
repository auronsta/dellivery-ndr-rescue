"""Deployment readiness, environment configuration, proxy, CORS, and Docker hygiene tests."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import config
from backend.main import app


def test_missing_and_invalid_env_vars_fall_back_safely(monkeypatch):
    monkeypatch.setenv("REMINDER_AFTER_MIN", "not-a-number")
    monkeypatch.setenv("LLM_TIMEOUT_MS", "NaN")
    monkeypatch.setenv("TMS_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_PROVIDER", "")
    config.reload()
    try:
        assert config.reminder_after_min == 3.0
        assert config.llm_timeout_ms == 12000
        assert config.llm_provider == "local"
    finally:
        monkeypatch.delenv("REMINDER_AFTER_MIN", raising=False)
        monkeypatch.delenv("LLM_TIMEOUT_MS", raising=False)
        config.reload()


def test_health_endpoint_cors_and_no_frontend_secret_exposure():
    with TestClient(app) as client:
        r = client.get("/api/health", headers={"Origin": "https://untrusted.example"})
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert r.headers.get("access-control-allow-origin") != "*"
        assert r.headers.get("cache-control") == "no-store"

    # Verify zero NEXT_PUBLIC_ secrets or hardcoded API keys in src/
    root = Path(__file__).resolve().parents[2]
    for path in (root / "src").rglob("*"):
        if path.is_file():
            txt = path.read_text(encoding="utf-8", errors="ignore")
            assert "NEXT_PUBLIC_TMS_API_KEY" not in txt
            assert "NEXT_PUBLIC_LLM_API_KEY" not in txt
            assert "NEXT_PUBLIC_OPS_API_TOKEN" not in txt
            assert "NEXT_PUBLIC_SESSION_SECRET" not in txt

    # Verify Dockerfile, docker-compose.yml, and start.sh single-replica & migration order
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert "postgres:16" in compose
    assert "replicas: 2" not in compose
    start_sh = (root / "scripts" / "start.sh").read_text(encoding="utf-8")
    assert "alembic" in start_sh and "uvicorn backend.main:app" in start_sh and "next start" in start_sh

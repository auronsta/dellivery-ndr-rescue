"""Pytest fixtures isolating DB handles, rate limits, and config per test."""

from __future__ import annotations

import pytest

from backend.config import config
from backend.db import init_db, reset_db_handle
from backend.main import reset_agent
from backend.security import reset_rate_limits


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path):
    prev_db = config.db_path
    prev_url = config.db_url
    prev_provider = config.llm_provider
    prev_ops_token = config.ops_api_token
    prev_sess = config.session_secret
    prev_brands = list(config.ops_allowed_brands)
    prev_eval = config.eval_hooks_enabled
    prev_jobs = config.disable_background_jobs
    prev_wh = config.webhook_secret

    db_file = str(tmp_path / "test.db")
    config.db_path = db_file
    config.db_url = f"file:{db_file}"
    config.llm_provider = "local"
    config.ops_api_token = ""
    config.session_secret = "test-session-secret"
    config.ops_allowed_brands = []
    config.eval_hooks_enabled = True
    config.disable_background_jobs = True
    config.webhook_secret = ""

    reset_db_handle()
    reset_agent()
    reset_rate_limits()
    init_db(db_file)

    yield tmp_path

    reset_db_handle()
    reset_agent()
    reset_rate_limits()
    config.db_path = prev_db
    config.db_url = prev_url
    config.llm_provider = prev_provider
    config.ops_api_token = prev_ops_token
    config.session_secret = prev_sess
    config.ops_allowed_brands = prev_brands
    config.eval_hooks_enabled = prev_eval
    config.disable_background_jobs = prev_jobs
    config.webhook_secret = prev_wh

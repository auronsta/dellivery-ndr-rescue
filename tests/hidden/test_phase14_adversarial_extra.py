"""Phase 14 additional adversarial tests: LLM backoff/Retry-After, attachments, embedded STOP, and PostgreSQL eval contracts."""

from __future__ import annotations

import asyncio
import os
import uuid

from fastapi.testclient import TestClient
import pytest

import backend.llm as llm_mod
from backend.config import config
from backend.db import init_db, list_writes, reset_db_handle
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent, reset_agent
from backend.time_utils import add_days, is_sunday, ist_ymd


def _valid_next_day() -> str:
    d = add_days(ist_ymd(), 1)
    return add_days(d, 1) if is_sunday(d) else d


def test_llm_honors_retry_after_and_retries_429_then_succeeds(monkeypatch):
    monkeypatch.setattr(config, "llm_provider", "openai")
    monkeypatch.setattr(config, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(config, "llm_api_key", "sk-test-1234567890")
    sleeps: list[float] = []

    async def fake_sleep(delay: float):
        sleeps.append(delay)

    monkeypatch.setattr(llm_mod.asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    async def fake_call_openai(**kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            return 429, {"Retry-After": "0.5"}, {"error": {"message": "rate limit"}}
        return 200, {}, {
            "choices": [{"message": {"content": '{"intent":"confirm","language":"en","confidence":0.95}'}}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 12},
        }

    monkeypatch.setattr(llm_mod, "_call_openai", fake_call_openai)
    res = asyncio.run(llm_mod.chat(system="s", user="u", json_mode=True))
    assert calls["n"] == 3
    assert res["provider_status"] == "remote_ok"
    assert res["attempts"] == 3
    assert res["data"]["intent"] == "confirm"
    assert len(sleeps) == 2 and all(s >= 0.5 for s in sleeps)


def test_llm_401_does_not_retry_and_429_exhaustion_marks_rate_limited(monkeypatch):
    monkeypatch.setattr(config, "llm_provider", "openai")
    monkeypatch.setattr(config, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(config, "llm_api_key", "sk-test-bad")

    async def noop_sleep(_d: float):
        return None

    monkeypatch.setattr(llm_mod.asyncio, "sleep", noop_sleep)

    auth_calls = {"n": 0}

    async def fake_401(**kwargs):
        auth_calls["n"] += 1
        return 401, {}, {"error": {"message": "unauthorized"}}

    monkeypatch.setattr(llm_mod, "_call_openai", fake_401)
    with pytest.raises(llm_mod.LlmError) as exc_401:
        asyncio.run(llm_mod.chat(system="s", user="u", json_mode=True))
    assert auth_calls["n"] == 1
    assert exc_401.value.provider_status == "auth_error"
    assert exc_401.value.retryable is False

    rl_calls = {"n": 0}

    async def fake_429(**kwargs):
        rl_calls["n"] += 1
        return 429, {"retry-after": "1"}, {"error": {"message": "too many requests"}}

    monkeypatch.setattr(llm_mod, "_call_openai", fake_429)
    with pytest.raises(llm_mod.LlmError) as exc_429:
        asyncio.run(llm_mod.chat(system="s", user="u", json_mode=True))
    assert rl_calls["n"] == 4
    assert exc_429.value.provider_status == "rate_limited"
    assert exc_429.value.retryable is True

    fast_calls = {"n": 0}

    async def fake_rpd_exhausted(**kwargs):
        fast_calls["n"] += 1
        return 429, {"Retry-After": "864", "x-should-retry": "false"}, {"error": {"message": "RPD exceeded"}}

    monkeypatch.setattr(llm_mod, "_call_openai", fake_rpd_exhausted)
    with pytest.raises(llm_mod.LlmError) as exc_fast:
        asyncio.run(llm_mod.chat(system="s", user="u", json_mode=True))
    assert fast_calls["n"] == 1
    assert exc_fast.value.provider_status == "rate_limited"


def test_stop_inside_sentence_opts_out_while_bus_stop_does_not():
    tms = FakeTms()
    get_agent().client_factory = lambda _k: tms

    with TestClient(app) as client:
        # 1. Embedded STOP in a longer polite sentence triggers opt_out & suppresses later contact
        cid1 = client.post("/api/eval/conversations", json={"awb": "DLV-STOP-EMB-1", "tms_api_key": "k-emb"}).json()["conversation_id"]
        r1 = client.post(f"/api/eval/conversations/{cid1}/messages", json={"text": "Hi, please stop messaging me about this order right now."})
        assert r1.status_code == 200
        assert [w["action"] for w in list_writes("DLV-STOP-EMB-1")] == ["opt_out"]
        after = client.post(f"/api/eval/conversations/{cid1}/messages", json={"text": "Actually deliver tomorrow morning"})
        assert after.status_code == 200
        assert after.json()["messages"] == []

        # 2. Location "near bus stop" must NOT trigger opt_out; routes to address update instead
        cid2 = client.post("/api/eval/conversations", json={"awb": "DLV-BUS-STOP-2", "tms_api_key": "k-emb"}).json()["conversation_id"]
        r2 = client.post(
            f"/api/eval/conversations/{cid2}/messages",
            json={"text": "Address is Flat 12 MG Road near bus stop 560001"},
        )
        assert r2.status_code == 200
        assert not any(w["action"] == "opt_out" for w in list_writes("DLV-BUS-STOP-2"))


def test_unsupported_attachment_and_media_tokens_never_confirm_action():
    tms = FakeTms()
    get_agent().client_factory = lambda _k: tms

    with TestClient(app) as client:
        cid = client.post("/api/eval/conversations", json={"awb": "DLV-IMG-1", "tms_api_key": "k-img"}).json()["conversation_id"]
        for payload in ("[image]", "<media omitted>", "📷", "screenshot_address.png"):
            res = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": payload})
            assert res.status_code == 200
            body = res.json()
            assert list(body.keys()) == ["messages"]
            assert len(body["messages"]) == 1
            assert "confirmed" not in body["messages"][0]["text"].lower()
        assert len(list_writes("DLV-IMG-1")) == 0


def test_eval_endpoints_real_postgres_contract_and_error_sanitization(monkeypatch):
    pg_url = os.environ.get("TEST_POSTGRES_URL")
    if not pg_url:
        env_url = os.environ.get("DATABASE_URL") or ""
        if env_url.startswith("postgresql"):
            pg_url = f"{env_url.rsplit('/', 1)[0]}/dellivery_ndr_test"
        else:
            pg_url = "postgresql+psycopg://dellivery:dellivery@localhost:5432/dellivery_ndr_test"

    try:
        import psycopg
        with psycopg.connect(pg_url.replace("+psycopg", ""), connect_timeout=2):
            pass
    except Exception:
        pytest.skip("PostgreSQL test database is not reachable")

    monkeypatch.setenv("DATABASE_URL", pg_url)
    config.db_url = pg_url
    config.db_path = pg_url
    reset_db_handle()
    reset_agent()
    alembic_cfg = None
    from pathlib import Path
    from alembic import command
    from alembic.config import Config as AlembicConfig
    alembic_cfg = AlembicConfig(str(Path(__file__).resolve().parent.parent.parent / "alembic.ini"))
    command.upgrade(alembic_cfg, "head")
    init_db(pg_url)

    tms = FakeTms()
    get_agent().client_factory = lambda _k: tms
    awb = f"DLV-PG-EVAL-{uuid.uuid4().hex[:8]}"

    with TestClient(app) as client:
        s = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "pg-eval-key"})
        assert s.status_code == 200
        s_json = s.json()
        assert set(s_json.keys()) == {"conversation_id", "messages"}
        assert isinstance(s_json["conversation_id"], str) and len(s_json["messages"]) == 1

        m = client.post(
            f"/api/eval/conversations/{s_json['conversation_id']}/messages",
            json={"text": f"Please deliver {_valid_next_day()} morning"},
        )
        assert m.status_code == 200
        assert set(m.json().keys()) == {"messages"}

        m2 = client.post(
            f"/api/eval/conversations/{s_json['conversation_id']}/messages",
            json={"text": "Yes confirm"},
        )
        assert m2.status_code == 200
        assert "booked" in m2.json()["messages"][0]["text"].lower() or "confirmed" in m2.json()["messages"][0]["text"].lower()
        assert len(list_writes(awb)) == 1
        assert list_writes(awb)[0]["status"] == "success"

        # Force internal exception on start and confirm no raw traceback or SQL is exposed
        async def boom_ndr(_awb: str):
            raise RuntimeError("SELECT * FROM postgresql secrets_table failed")

        tms.get_ndr_by_awb = boom_ndr  # type: ignore[method-assign]
        err_res = client.post("/api/eval/conversations", json={"awb": "DLV-BOOM-1", "tms_api_key": "pg-eval-key"})
        assert err_res.status_code == 502
        assert "SELECT" not in err_res.text and "secrets_table" not in err_res.text
        assert err_res.json()["error"]["message"] == "Could not start conversation"

    # Re-open fresh handle to verify durability on PostgreSQL 16
    reset_db_handle()
    init_db(pg_url)
    assert len(list_writes(awb)) == 1

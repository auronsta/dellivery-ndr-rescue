"""Adversarial API contract tests for /api/eval/* and related endpoints."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from backend.config import config
from backend.db import list_writes
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent
from backend.tms.client import TmsError


def _sample_ndr(awb: str = "DLV-HID-1", reason: str = "CUSTOMER_NOT_REACHABLE") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 699,
        "customer": {"name": "Asha Nair", "phone": "9810012345", "preferred_language": "en"},
        "address": {"line1": "12 MG Road", "landmark": "Metro", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_eval_start_malformed_missing_types_and_bounds():
    class OkTms(FakeTms):
        async def get_ndr_by_awb(self, awb: str):
            if awb == "UNKNOWN-AWB":
                return None
            return _sample_ndr(awb)

    get_agent().client_factory = lambda _k: OkTms()

    with TestClient(app) as client:
        # Missing body, empty JSON, malformed JSON, non-object JSON
        assert client.post("/api/eval/conversations").status_code == 400
        assert client.post("/api/eval/conversations", json={}).status_code == 400
        assert client.post("/api/eval/conversations", content="{bad", headers={"Content-Type": "application/json"}).status_code == 400
        assert client.post("/api/eval/conversations", json=["awb", "key"]).status_code == 400
        assert client.post("/api/eval/conversations", json="string").status_code == 400

        # Missing or whitespace AWB / TMS key
        assert client.post("/api/eval/conversations", json={"awb": "   ", "tms_api_key": "k"}).status_code == 400
        assert client.post("/api/eval/conversations", json={"awb": "DLV-1", "tms_api_key": "   "}).status_code == 400

        # Non-string JSON field types must be rejected (not silently stringified)
        for bad_body in (
            {"awb": 12345, "tms_api_key": "k"},
            {"awb": "DLV-1", "tms_api_key": True},
            {"awb": ["DLV-1"], "tms_api_key": "k"},
            {"awb": {"id": "DLV-1"}, "tms_api_key": "k"},
        ):
            r = client.post("/api/eval/conversations", json=bad_body)
            assert r.status_code == 400

        # Oversized or control-char AWB
        assert client.post("/api/eval/conversations", json={"awb": "A" * 200, "tms_api_key": "k"}).status_code == 400
        assert client.post("/api/eval/conversations", json={"awb": "DLV\x001", "tms_api_key": "k"}).status_code == 400

        # Incorrect Content-Type on valid JSON vs plain text
        r_ct = client.post("/api/eval/conversations", content=b"not json", headers={"Content-Type": "text/plain"})
        assert r_ct.status_code in (400, 415)

        # Unknown AWB -> 404
        assert client.post("/api/eval/conversations", json={"awb": "UNKNOWN-AWB", "tms_api_key": "k"}).status_code == 404

        # Invalid HTTP methods -> 405 JSON error
        r_get = client.get("/api/eval/conversations")
        assert r_get.status_code == 405 and "error" in r_get.json()
        r_del = client.delete("/api/eval/conversations/c_123/messages")
        assert r_del.status_code == 405 and "error" in r_del.json()


def test_eval_exact_contract_extra_fields_unicode_and_sync_write():
    write_finished = {"flag": False}

    class SyncCheckTms(FakeTms):
        async def get_ndr_by_awb(self, awb: str):
            return _sample_ndr(awb)

        async def reattempt(self, awb: str, payload: dict, idempotency_key: str):
            await asyncio.sleep(0.05)
            res = await super().reattempt(awb, payload, idempotency_key)
            write_finished["flag"] = True
            return res

    get_agent().client_factory = lambda _k: SyncCheckTms()

    with TestClient(app) as client:
        # Unexpected extra properties are ignored; exact response keys preserved
        res = client.post(
            "/api/eval/conversations",
            json={"awb": "DLV-EXACT-1", "tms_api_key": "secret-tms-99", "extra_field": "ignored", "admin": True},
        )
        assert res.status_code == 200
        body = res.json()
        assert set(body.keys()) == {"conversation_id", "messages"}
        assert isinstance(body["conversation_id"], str)
        assert isinstance(body["messages"], list) and len(body["messages"]) >= 1
        for m in body["messages"]:
            assert set(m.keys()) == {"text"}
            assert "secret-tms-99" not in m["text"]

        cid = body["conversation_id"]

        # Non-string text types rejected with 400
        for bad_msg in ({}, {"text": None}, {"text": 123}, {"text": ["hi"]}, {"text": {"msg": "hi"}}, {"text": "x" * 2001}):
            r_bad = client.post(f"/api/eval/conversations/{cid}/messages", json=bad_msg)
            assert r_bad.status_code == 400, f"Expected 400 for {bad_msg}, got {r_bad.status_code}"

        # Unicode + emoji input works cleanly
        m1 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Tomorrow morning 📦✅", "ignored": 1})
        assert m1.status_code == 200
        assert set(m1.json().keys()) == {"messages"}
        assert all(set(m.keys()) == {"text"} for m in m1.json()["messages"])
        assert write_finished["flag"] is False

        # Confirmation MUST wait until TMS write-back completes
        m2 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes confirm"})
        assert m2.status_code == 200
        assert write_finished["flag"] is True
        assert set(m2.json().keys()) == {"messages"}
        assert len(list_writes("DLV-EXACT-1")) == 1

        # No debug info or secrets anywhere in responses
        combined = json.dumps(m2.json()).lower()
        for leak in ("traceback", "sqlalchemy", "secret-tms-99", "9810012345"):
            assert leak not in combined


def test_eval_failed_tms_write_never_claims_success():
    class FailingWriteTms(FakeTms):
        async def get_ndr_by_awb(self, awb: str):
            return _sample_ndr(awb)

        async def reattempt(self, awb: str, payload: dict, idempotency_key: str):
            raise TmsError("TMS unavailable", status=503, code="UNAVAILABLE", retryable=True)

        async def get_shipment(self, awb: str):
            raise TmsError("TMS unavailable", status=503, code="UNAVAILABLE", retryable=True)

    get_agent().client_factory = lambda _k: FailingWriteTms()
    with TestClient(app) as client:
        s = client.post("/api/eval/conversations", json={"awb": "DLV-FAIL-1", "tms_api_key": "k-fail"})
        cid = s.json()["conversation_id"]
        client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Tomorrow morning"})
        res = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes confirm"})
        assert res.status_code == 200
        txt = " ".join(m["text"].lower() for m in res.json()["messages"])
        assert "done!" not in txt
        assert "booked" not in txt
        assert "confirmed" not in txt


def test_eval_concurrent_starts_and_messages_no_duplicates():
    class OkTms(FakeTms):
        async def get_ndr_by_awb(self, awb: str):
            return _sample_ndr(awb)

    get_agent().client_factory = lambda _k: OkTms()
    with TestClient(app) as client:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            starts = list(
                pool.map(lambda _i: client.post("/api/eval/conversations", json={"awb": "DLV-CONC-1", "tms_api_key": "k-c"}), range(6))
            )
        assert all(r.status_code == 200 for r in starts)
        assert len({r.json()["conversation_id"] for r in starts}) == 1
        cid = starts[0].json()["conversation_id"]

        client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Tomorrow evening"})
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            confs = list(
                pool.map(lambda _i: client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes confirm"}), range(5))
            )
        assert all(r.status_code == 200 for r in confs)
        assert len(list_writes("DLV-CONC-1")) == 1


@settings(max_examples=25, derandomize=True, deadline=None)
@given(
    awb=st.text(alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), whitelist_characters="-_"), min_size=1, max_size=40),
    msg=st.text(min_size=1, max_size=120).filter(lambda s: s.strip() and not any(ord(c) < 32 for c in s)),
)
def test_property_eval_endpoints_never_500_on_valid_strings(awb: str, msg: str):
    class PropTms(FakeTms):
        async def get_ndr_by_awb(self, target: str):
            return _sample_ndr(target)

    get_agent().client_factory = lambda _k: PropTms()
    with TestClient(app) as client:
        s = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": "k-prop"})
        assert s.status_code == 200
        body = s.json()
        assert set(body.keys()) == {"conversation_id", "messages"}
        r = client.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": msg})
        assert r.status_code == 200
        rb = r.json()
        assert set(rb.keys()) == {"messages"}
        assert isinstance(rb["messages"], list)

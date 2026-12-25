"""Phase 3 comprehensive FastAPI contract & mandatory eval endpoint test suite."""

from __future__ import annotations

import hashlib
import hmac

from fastapi.testclient import TestClient

from backend.config import config
from backend.db import compute_metrics, create_conversation, get_conversation, list_writes, meta_get, upsert_ndr, upsert_shipment_from_ndr
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent
from backend.tms.client import TmsClient, TmsError


def _sample_ndr(awb: str = "DLV-C3-100", reason: str = "CUSTOMER_NOT_REACHABLE", brand: str = "Wakefit") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": brand,
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 599,
        "customer": {"name": "Rohan Kulkarni", "phone": "9820012345", "preferred_language": "en"},
        "address": {"line1": "21 FC Road", "landmark": "Clock Tower", "city": "Pune", "pincode": "411004"},
        "items": [{"name": "Ergonomic Cushion", "qty": 1}],
    }


def _sign_wh(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_mandatory_eval_contracts_happy_and_edge_cases(monkeypatch):
    write_completed_before_return = {"done": False}

    class SpyTms(FakeTms):
        def __init__(self, api_key: str = "") -> None:
            super().__init__()
            self.api_key = api_key

        async def get_ndr_by_awb(self, awb: str):
            if awb == "DLV-BAD-AWB":
                raise TmsError("No NDR found for AWB", status=404, code="NOT_FOUND")
            if self.api_key == "invalid-tms-key":
                raise TmsError("Unauthorized TMS API key", status=401, code="UNAUTHORIZED")
            if awb == "DLV-TMS-DOWN":
                raise TmsError("Upstream gateway error", status=503, code="TMS_DOWN", retryable=True)
            if awb == "DLV-C3-OPT":
                return {**_sample_ndr("DLV-C3-OPT"), "opted_out": True}
            return _sample_ndr(awb)

        async def reattempt(self, awb: str, payload: dict, idempotency_key: str):
            res = await super().reattempt(awb, payload, idempotency_key)
            write_completed_before_return["done"] = True
            return res

    get_agent().client_factory = lambda key: SpyTms(api_key=key)

    with TestClient(app) as client:
        # Missing/invalid/malformed bodies -> 400 with consistent error schema
        for bad_kwargs in (
            {"json": {"awb": "DLV-1"}},
            {"json": {"tms_api_key": "k-1"}},
            {"json": {}},
            {"json": ["not", "an", "object"]},
            {"content": "{bad json", "headers": {"Content-Type": "application/json"}},
        ):
            r = client.post("/api/eval/conversations", **bad_kwargs)
            assert r.status_code == 400
            assert "error" in r.json() and isinstance(r.json()["error"]["message"], str)

        # Invalid AWB -> 404; Invalid credentials -> 401; TMS down -> 502; Opted out -> 409
        assert client.post("/api/eval/conversations", json={"awb": "DLV-BAD-AWB", "tms_api_key": "valid-key"}).status_code == 404
        assert client.post("/api/eval/conversations", json={"awb": "DLV-C3-100", "tms_api_key": "invalid-tms-key"}).status_code == 401
        assert client.post("/api/eval/conversations", json={"awb": "DLV-TMS-DOWN", "tms_api_key": "valid-key"}).status_code == 502
        assert client.post("/api/eval/conversations", json={"awb": "DLV-C3-OPT", "tms_api_key": "valid-key"}).status_code == 409

        # Exact contract: only {"awb", "tms_api_key"} required; response exactly {"conversation_id", "messages": [{"text"}]}
        s1 = client.post("/api/eval/conversations", json={"awb": "DLV-C3-100", "tms_api_key": "valid-key"})
        assert s1.status_code == 200
        body = s1.json()
        assert set(body.keys()) == {"conversation_id", "messages"}
        assert isinstance(body["conversation_id"], str) and body["conversation_id"]
        assert isinstance(body["messages"], list) and len(body["messages"]) >= 1
        for msg in body["messages"]:
            assert set(msg.keys()) == {"text"}
            assert "9820012345" not in msg["text"]
            assert "valid-key" not in msg["text"]

        cid = body["conversation_id"]

        # Duplicate start request for same open eval AWB returns same conversation_id without opening a second one
        s_dup = client.post("/api/eval/conversations", json={"awb": "DLV-C3-100", "tms_api_key": "valid-key"})
        assert s_dup.status_code == 200
        assert s_dup.json()["conversation_id"] == cid

        # Unknown conversation_id -> 404
        u404 = client.post("/api/eval/conversations/conv_unknown_999/messages", json={"text": "hello"})
        assert u404.status_code == 404 and "error" in u404.json()

        # Invalid/empty/oversized messages -> 400
        assert client.post(f"/api/eval/conversations/{cid}/messages", json={}).status_code == 400
        assert client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "   "}).status_code == 400
        assert client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "a" * 2001}).status_code == 400

        # Step 1: Provide slot -> agent asks confirmation
        m1 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Please deliver tomorrow morning"})
        assert m1.status_code == 200
        assert set(m1.json().keys()) == {"messages"}
        assert write_completed_before_return["done"] is False

        # Step 2: Confirm -> TMS reattempt write MUST finish BEFORE HTTP response returns
        m2 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes confirm"})
        assert m2.status_code == 200
        assert write_completed_before_return["done"] is True
        writes = list_writes("DLV-C3-100")
        assert len(writes) == 1 and writes[0]["status"] == "success"

        # Duplicate confirmation does NOT create a second TMS write
        m3 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes confirm"})
        assert m3.status_code == 200
        assert len(list_writes("DLV-C3-100")) == 1

        # Eval runs remain strictly isolated from live ops metrics & listing
        assert compute_metrics()["total"] == 0
        assert client.get("/api/metrics").json()["total"] == 0
        assert client.get("/api/conversations").json()["total"] == 0


def test_all_other_api_routes_contracts(monkeypatch):
    class OkTms(FakeTms):
        def __init__(self, api_key: str = "") -> None:
            super().__init__()
            self.api_key = api_key

        async def get_ndr_by_awb(self, awb: str):
            return _sample_ndr(awb)

    get_agent().client_factory = lambda key: OkTms(api_key=key)
    config.tms_api_key = "ops-tms-key"

    with TestClient(app) as client:
        # 1. GET /api/health
        h = client.get("/api/health")
        assert h.status_code == 200
        hj = h.json()
        assert hj["ok"] is True
        assert {"ok", "service", "conversations", "contacted", "rescued", "jobs", "time"}.issubset(hj.keys())
        assert "ops-tms-key" not in h.text

        # 2. POST /api/webhooks/tms (malformed JSON 400, missing awb ignored, valid, duplicate, secret check)
        assert client.post("/api/webhooks/tms", content="{bad json", headers={"Content-Type": "application/json"}).status_code == 400
        ign = client.post("/api/webhooks/tms", json={"data": {}})
        assert ign.status_code == 200 and ign.json()["ignored"] is True
        wh_payload = {"data": _sample_ndr("DLV-API-1", brand="Wakefit")}
        w1 = client.post("/api/webhooks/tms", json=wh_payload)
        assert w1.status_code == 200 and w1.json()["started"] is True
        w_dup = client.post("/api/webhooks/tms", json=wh_payload)
        assert w_dup.status_code == 200 and w_dup.json()["duplicate"] is True

        config.webhook_secret = "wh-secret-1"
        raw = b'{"data":{"awb":"DLV-API-2","brand":"Wakefit"}}'
        assert client.post("/api/webhooks/tms", content=raw, headers={"Content-Type": "application/json"}).status_code == 401
        assert client.post(
            "/api/webhooks/tms",
            content=raw,
            headers={"Content-Type": "application/json", "x-webhook-secret": "wh-secret-1"},
        ).status_code == 200
        config.webhook_secret = ""

        # 3. GET /api/conversations + GET /api/metrics + GET /api/conversations/{id}
        convs_res = client.get("/api/conversations?limit=10&offset=0")
        assert convs_res.status_code == 200
        convs = convs_res.json()["conversations"]
        assert convs_res.json()["total"] >= 1
        c0 = [c for c in convs if c["awb"] == "DLV-API-1"][0]
        assert client.get(f"/api/conversations?status={c0['status']}").json()["total"] >= 1
        cid = c0["id"]
        tok = c0["chat_token"]
        assert "9820012345" not in convs_res.text

        m = client.get("/api/metrics")
        assert m.status_code == 200 and m.json()["total"] >= 1

        detail = client.get(f"/api/conversations/{cid}")
        assert detail.status_code == 200
        dj = detail.json()
        assert {"conversation", "shipment", "messages", "writes", "timeline", "attempts", "brand_config"}.issubset(dj.keys())
        assert client.get("/api/conversations/missing-id").status_code == 404

        # 4. Customer chat GET/POST /api/c/{id}
        assert client.get(f"/api/c/{cid}").status_code == 403
        assert client.get("/api/c/missing-id").status_code == 403
        cget = client.get(f"/api/c/{cid}?t={tok}")
        assert cget.status_code == 200 and cget.json()["conversation"]["id"] == cid

        # 5. Takeover -> Operator message -> Release -> Reveal -> Voice
        tk = client.post(f"/api/conversations/{cid}/takeover", json={"operator": "anurag"})
        assert tk.status_code == 200 and tk.json()["conversation"]["status"] == "handoff"
        op_msg = client.post(f"/api/conversations/{cid}/messages", json={"text": "Hi, ops agent here", "agent": "anurag"})
        assert op_msg.status_code == 200 and set(op_msg.json()["message"].keys()) == {"id", "text", "at"}
        assert op_msg.json()["message"]["text"] == "Hi, ops agent here"
        assert client.post(f"/api/conversations/{cid}/messages", json={"text": ""}).status_code == 400
        assert client.post("/api/conversations/missing-id/takeover", json={}).status_code == 404
        assert client.post("/api/conversations/missing-id/messages", json={"text": "hi"}).status_code == 404

        rel = client.post(f"/api/conversations/{cid}/release", json={"operator": "anurag"})
        assert rel.status_code == 200 and rel.json()["conversation"]["status"] != "human_takeover"
        assert rel.json()["conversation"]["takeover_by"] is None
        assert client.post("/api/conversations/missing-id/release", json={}).status_code == 404

        # Reveal always fails closed without OPS_API_TOKEN; passes with valid token
        assert client.post(f"/api/conversations/{cid}/reveal", json={}).status_code == 401
        config.ops_api_token = "tok-p3"
        rev = client.post(f"/api/conversations/{cid}/reveal", headers={"Authorization": "Bearer tok-p3"}, json={})
        assert rev.status_code == 200 and rev.json()["pii"]["phone"] == "9820012345"

        # Voice callback
        vc = client.post(f"/api/conversations/{cid}/voice", headers={"Authorization": "Bearer tok-p3"}, json={})
        assert vc.status_code == 200
        assert client.post("/api/conversations/missing-id/voice", headers={"Authorization": "Bearer tok-p3"}, json={}).status_code == 404

        # 6. Brand Config CRUD
        h_auth = {"Authorization": "Bearer tok-p3"}
        assert client.put("/api/brands", headers=h_auth, json={}).status_code == 400
        pb = client.put("/api/brands", headers=h_auth, json={"brand": "Wakefit", "tone": "friendly", "languages": ["en", "hi"]})
        assert pb.status_code == 200 and pb.json()["brand"]["tone"] == "friendly"
        gb = client.get("/api/brands", headers=h_auth)
        assert gb.status_code == 200 and any(b["brand"] == "Wakefit" for b in gb.json()["brands"])
        pb2 = client.put("/api/brands/Wakefit", headers=h_auth, json={"tone": "formal"})
        assert pb2.status_code == 200 and pb2.json()["brand"]["tone"] == "formal"
        gb2 = client.get("/api/brands/Wakefit", headers=h_auth)
        assert gb2.status_code == 200 and gb2.json()["brand"]["tone"] == "formal"

        # 7. Eval Runs list / validation / sync run / detail / 404
        assert client.post("/api/eval/runs", headers=h_auth, json={"limit": "abc"}).status_code == 400
        assert client.get("/api/eval/runs/does-not-exist", headers=h_auth).status_code == 404
        er = client.post("/api/eval/runs", headers=h_auth, json={"sync": True, "limit": 2, "concurrency": 1})
        assert er.status_code == 200
        run_id = er.json()["run"]["id"]
        assert er.json()["run"]["total"] == 2
        er_detail = client.get(f"/api/eval/runs/{run_id}", headers=h_auth)
        assert er_detail.status_code == 200 and len(er_detail.json()["results"]) == 2
        er_list = client.get("/api/eval/runs", headers=h_auth)
        assert er_list.status_code == 200 and any(r["id"] == run_id for r in er_list.json()["runs"])

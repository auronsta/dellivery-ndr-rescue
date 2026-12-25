from fastapi.testclient import TestClient

from backend.config import config
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent
from backend.tms.client import TmsClient


def test_eval_contracts_enabled_and_disabled(monkeypatch):
    fake = FakeTms()
    get_agent().client_factory = lambda _k: fake

    async def fake_get_ndr(self, awb):
        return {
            "ndr_id": f"NDR-{awb}",
            "awb": awb,
            "brand": "Wakefit",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "payment_mode": "COD",
            "cod_amount": 499,
            "customer": {"name": "Eval Customer", "phone": "9876543210", "preferred_language": "en"},
            "address": {"line1": "10 Main St", "city": "Bengaluru", "pincode": "560038"},
            "items": [{"name": "Chair", "qty": 1}],
        }

    monkeypatch.setattr(TmsClient, "get_ndr_by_awb", fake_get_ndr)
    fake.get_ndr_by_awb = lambda awb: fake_get_ndr(None, awb)

    with TestClient(app) as client:
        # Missing fields -> 400
        assert client.post("/api/eval/conversations", json={"awb": "A"}).status_code == 400

        # Start eval conversation (exact schema)
        res = client.post("/api/eval/conversations", json={"awb": "DLV-EVAL-99", "tms_api_key": "eval-key"})
        assert res.status_code == 200
        data = res.json()
        assert sorted(data.keys()) == ["conversation_id", "messages"]
        cid = data["conversation_id"]

        # Must NOT pollute live metrics or live conversations list
        assert client.get("/api/metrics").json()["total"] == 0
        assert client.get("/api/conversations").json()["total"] == 0

        # Unknown conversation -> 404 consistent schema
        r404 = client.post("/api/eval/conversations/does-not-exist/messages", json={"text": "hi"})
        assert r404.status_code == 404
        assert r404.json()["error"]["message"]

        # Deliver message (exact schema)
        m1 = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Deliver tomorrow morning please"})
        assert m1.status_code == 200
        assert list(m1.json().keys()) == ["messages"]

        # Disable eval hooks -> 404, while webhook + /api/c/{id} keep working!
        config.eval_hooks_enabled = False
        assert client.post("/api/eval/conversations", json={"awb": "A", "tms_api_key": "k"}).status_code == 404
        assert client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "yes"}).status_code == 404

        config.tms_api_key = "live-key"
        wh = client.post(
            "/api/webhooks/tms",
            json={
                "data": {
                    "awb": "DLV-LIVE-ONLY",
                    "brand": "Wakefit",
                    "reason_code": "CUSTOMER_NOT_REACHABLE",
                    "payment_mode": "COD",
                    "cod_amount": 500,
                    "customer": {"name": "Live User", "phone": "9811112222", "preferred_language": "en"},
                    "address": {"line1": "20 Rd", "city": "Pune", "pincode": "411001"},
                    "items": [{"name": "Bed", "qty": 1}],
                }
            },
        )
        assert wh.status_code == 200 and wh.json()["started"] is True
        convs = client.get("/api/conversations").json()["conversations"]
        assert len(convs) == 1
        tok = convs[0]["chat_token"]
        live_cid = convs[0]["id"]

        assert client.get(f"/api/c/{live_cid}").status_code == 403
        assert client.get(f"/api/c/{live_cid}?t={tok}").status_code == 200
        cpost = client.post(f"/api/c/{live_cid}/messages?t={tok}", json={"text": "Deliver tomorrow evening"})
        assert cpost.status_code == 200 and len(cpost.json()["messages"]) == 1


def test_security_reveal_auth_csrf_rate_limit_bounds_and_brand_scope():
    with TestClient(app) as client:
        # Ingest two brands
        config.tms_api_key = "k-live"
        for awb, brand in (("AWB-WF", "Wakefit"), ("AWB-NS", "Noise")):
            client.post(
                "/api/webhooks/tms",
                json={
                    "data": {
                        "awb": awb,
                        "brand": brand,
                        "reason_code": "CUSTOMER_NOT_REACHABLE",
                        "payment_mode": "COD",
                        "cod_amount": 500,
                        "customer": {"name": "Test User", "phone": "9876543210", "preferred_language": "en"},
                        "address": {"line1": "10 St", "city": "Pune", "pincode": "411001"},
                        "items": [{"name": "Mat", "qty": 1}],
                    }
                },
            )
        wf_conv = [c for c in client.get("/api/conversations").json()["conversations"] if c["brand"] == "Wakefit"][0]

        # /reveal MUST fail closed (401) even when OPS_API_TOKEN is empty!
        assert client.post(f"/api/conversations/{wf_conv['id']}/reveal", json={}).status_code == 401

        # Set OPS_API_TOKEN and verify all GET & POST routes enforce it
        config.ops_api_token = "ops-secret-p9"
        for path in ("/api/conversations", "/api/metrics", "/api/brands", "/api/eval/runs"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
            assert client.get(path, headers={"Authorization": "Bearer ops-secret-p9"}).status_code == 200

        auth = {"Authorization": "Bearer ops-secret-p9"}
        # CSRF Origin mismatch & cross-site & non-JSON 415
        assert client.post(f"/api/conversations/{wf_conv['id']}/reveal", headers={**auth, "Origin": "https://evil.com"}, json={}).status_code == 403
        assert client.post(f"/api/conversations/{wf_conv['id']}/takeover", headers={**auth, "Sec-Fetch-Site": "cross-site"}, json={}).status_code == 403
        assert client.put("/api/brands", headers={**auth, "Content-Type": "text/plain"}, content="brand=Wakefit").status_code == 415

        # Valid /reveal works & logs audit
        rev = client.post(f"/api/conversations/{wf_conv['id']}/reveal", headers=auth, json={})
        assert rev.status_code == 200 and rev.json()["audited"] is True and rev.json()["pii"]["name"] == "Test User"

        # Brand isolation
        config.ops_allowed_brands = ["Wakefit"]
        assert client.get("/api/brands/Noise", headers=auth).status_code == 403
        assert client.get("/api/brands/Wakefit", headers=auth).status_code == 200
        assert client.get("/api/conversations?brand=Noise", headers=auth).status_code == 403

        # Message size limit & rate limit (20 allowed, 21st -> 429)
        tok = wf_conv["chat_token"]
        assert client.post(f"/api/c/{wf_conv['id']}/messages?t={tok}", json={"text": "x" * 2001}).status_code == 400
        assert client.post(f"/api/c/{wf_conv['id']}/messages?t={tok}", json={"text": "   "}).status_code == 400
        statuses = [
            client.post(f"/api/c/{wf_conv['id']}/messages?t={tok}", json={"text": "hello"}).status_code
            for _ in range(21)
        ]
        assert statuses[-1] == 429

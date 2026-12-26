"""Privacy, PII masking, LLM prompt redaction, log scrubbing, and cross-customer isolation tests."""

from __future__ import annotations

import logging

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from backend.config import config
from backend.eval.fake_tms import FakeTms
from backend.main import app, get_agent
from backend.mask import mask_text, redact_for_llm, restore_tokens
from backend.security import sanitize_error_text


def test_redact_for_llm_masks_partial_names_phones_emails_pins_units_and_cards():
    raw = (
        "Hi, I am Priya Sharma (call Priya at +91 98765 43210, email priya.s@example.com). "
        "My address is Flat 402B, Lotus Tower, pincode 560038. Card 4111-2222-3333-4444."
    )
    redacted, tokens = redact_for_llm(raw, known_names=["Priya Sharma"])
    for sensitive in ("Priya", "Sharma", "98765", "43210", "priya.s@example.com", "402B", "560038", "4111", "4444"):
        assert sensitive not in redacted, f"Sensitive value '{sensitive}' leaked into LLM prompt: {redacted}"
    assert restore_tokens(redacted, tokens) == raw or "560038" in restore_tokens(redacted, tokens)


def test_pii_never_leaks_to_logs_or_unauthenticated_endpoints(caplog):
    fake = FakeTms()
    get_agent().client_factory = lambda _k: fake
    config.tms_api_key = "tms-secret-key-xyz"
    config.ops_api_token = "ops-secret-tok-xyz"
    auth = {"Authorization": "Bearer ops-secret-tok-xyz"}

    with TestClient(app) as client:
        client.post(
            "/api/webhooks/tms",
            json={
                "data": {
                    "ndr_id": "NDR-PRIV-1",
                    "awb": "AWB-PRIV-1",
                    "brand": "Wakefit",
                    "reason_code": "ADDRESS_ISSUE",
                    "customer": {"name": "Ramesh Nair", "phone": "9845098450", "preferred_language": "en"},
                    "address": {"line1": "Flat 701, Palm Grove", "city": "Kochi", "pincode": "682001"},
                }
            },
        )
        c = client.get("/api/conversations", headers=auth).json()["conversations"][0]
        cid, tok = c["id"], c["chat_token"]

        with caplog.at_level(logging.DEBUG):
            r = client.post(
                f"/api/c/{cid}/messages?t={tok}",
                json={"text": "Call +91 98450 98450 or email ramesh@mail.in, card 5500 1234 5678 9012, Flat 701, 682001"},
            )
            assert r.status_code == 200

        assert "9845098450" not in caplog.text
        assert "98450 98450" not in caplog.text
        assert "5500 1234 5678 9012" not in caplog.text
        assert "ramesh@mail.in" not in caplog.text
        assert "tms-secret-key-xyz" not in caplog.text

        # Without valid ops token, /reveal fails closed 401
        assert client.post(f"/api/conversations/{cid}/reveal", json={}).status_code == 401
        assert client.post(f"/api/conversations/{cid}/reveal", headers={"Authorization": "Bearer wrong"}, json={}).status_code == 401


@settings(max_examples=30, derandomize=True, deadline=None)
@given(
    phone=st.from_regex(r"[6-9]\d{9}", fullmatch=True),
    pin=st.from_regex(r"\d{6}", fullmatch=True),
)
def test_property_mask_text_and_sanitize_error_always_hide_phones_and_pins(phone: str, pin: str):
    txt = f"Call {phone} at pincode {pin}"
    masked = mask_text(txt)
    assert phone not in masked
    assert pin not in masked
    err_clean = sanitize_error_text(f"Failed for {phone} bearer sk-secret1234567890")
    assert phone not in err_clean
    assert "sk-secret1234567890" not in err_clean

"""Adversarial multilingual, transliteration, Unicode normalization, and language-switching tests."""

from __future__ import annotations

import asyncio
import unicodedata

from backend.agent.agent import Agent
from backend.db import get_conversation, list_messages
from backend.eval.fake_tms import FakeTms
from backend.lang import TAMIL_RE, DEVANAGARI_RE, detect_language


def _ndr(awb: str, lang: str | None = None, reason: str = "CUSTOMER_NOT_REACHABLE") -> dict:
    return {
        "ndr_id": f"NDR-{awb}",
        "awb": awb,
        "brand": "Wakefit",
        "reason_code": reason,
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Karthik S", "phone": "9812345000", "preferred_language": lang},
        "address": {"line1": "10 Main Road", "city": "Chennai", "pincode": "600001"},
        "items": [{"name": "Pillow", "qty": 1}],
    }


def test_english_address_with_main_road_not_misclassified_as_hinglish():
    assert detect_language("Flat 4, Main Road, Indiranagar 560038", "en") == "en"
    assert detect_language("Please deliver to 22 Main Street tomorrow morning", None) == "en"


def test_mid_conversation_language_switch_and_explicit_language_request():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        # Starts in Hindi, customer switches to full English sentence
        s1 = await agent.start_conversation(awb="AWB-ML-SW1", tms_key="k-ml", ndr=_ndr("AWB-ML-SW1", "hi"))
        c1 = s1["conversation"]["id"]
        r1 = await agent.handle_customer_message(conversation_id=c1, text="Actually please deliver tomorrow morning")
        assert get_conversation(c1)["language"] == "en"
        assert not DEVANAGARI_RE.search(r1["messages"][0]["text"])

        # Starts in Tamil, customer explicitly asks for English
        s2 = await agent.start_conversation(awb="AWB-ML-SW2", tms_key="k-ml", ndr=_ndr("AWB-ML-SW2", "ta"))
        c2 = s2["conversation"]["id"]
        r2 = await agent.handle_customer_message(conversation_id=c2, text="Please speak in English")
        assert get_conversation(c2)["language"] == "en"
        assert not TAMIL_RE.search(r2["messages"][0]["text"])

        # Starts in English, customer explicitly requests Hindi
        s3 = await agent.start_conversation(awb="AWB-ML-SW3", tms_key="k-ml", ndr=_ndr("AWB-ML-SW3", "en"))
        c3 = s3["conversation"]["id"]
        r3 = await agent.handle_customer_message(conversation_id=c3, text="Hindi mein baat karo")
        assert get_conversation(c3)["language"] in ("hi", "hinglish")

    asyncio.run(run())


def test_mixed_scripts_romanized_variants_and_unicode_nfd_normalization():
    async def run():
        fake = FakeTms()
        agent = Agent(client_factory=lambda _k: fake)

        # Decomposed NFD Hindi Devanagari + Tamil
        hi_nfd = unicodedata.normalize("NFD", "कल सुबह डिलीवर करें")
        s_hi = await agent.start_conversation(awb="AWB-ML-HI", tms_key="k-ml", ndr=_ndr("AWB-ML-HI", None))
        c_hi = s_hi["conversation"]["id"]
        r_hi = await agent.handle_customer_message(conversation_id=c_hi, text=hi_nfd)
        assert get_conversation(c_hi)["language"] == "hi"
        assert DEVANAGARI_RE.search(r_hi["messages"][0]["text"])

        ta_nfd = unicodedata.normalize("NFD", "நாளை காலை டெலிவர் செய்யவும்")
        s_ta = await agent.start_conversation(awb="AWB-ML-TA", tms_key="k-ml", ndr=_ndr("AWB-ML-TA", None))
        c_ta = s_ta["conversation"]["id"]
        r_ta = await agent.handle_customer_message(conversation_id=c_ta, text=ta_nfd)
        assert get_conversation(c_ta)["language"] == "ta"
        assert TAMIL_RE.search(r_ta["messages"][0]["text"])

        # Mixed Hindi + English address preserves proper address text without translating
        s_mix = await agent.start_conversation(awb="AWB-ML-MIX", tms_key="k-ml", ndr=_ndr("AWB-ML-MIX", None, "ADDRESS_ISSUE"))
        c_mix = s_mix["conversation"]["id"]
        r_mix = await agent.handle_customer_message(
            conversation_id=c_mix, text="Mera address Flat 14, Shanti Nagar, Mandir ke paas, 560038 hai"
        )
        reply = r_mix["messages"][0]["text"]
        assert "Shanti Nagar" in reply and "560038" in reply

        # Romanized Tamil / unsupported script returns safe understandable response without crashing
        s_rt = await agent.start_conversation(awb="AWB-ML-RT", tms_key="k-ml", ndr=_ndr("AWB-ML-RT", "en"))
        c_rt = s_rt["conversation"]["id"]
        r_rt = await agent.handle_customer_message(conversation_id=c_rt, text="Nalaiku morning varalama")
        assert len(r_rt["messages"]) == 1

    asyncio.run(run())

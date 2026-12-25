from backend.lang import asks_for_promise, detect_language, is_stop_request, looks_abusive
from backend.mask import mask_phone, mask_text, redact_for_llm, restore_tokens


def test_mask_phone_and_text():
    assert mask_phone("9876543210") == "98••••••10"
    assert mask_phone("+91 98765-43210") == "98••••••10"
    assert mask_phone("12345") == "••••••"

    masked = mask_text("Call +91 98765 43210 or mail priya@shop.in pincode 560038")
    assert "98765" not in masked
    assert "priya@" not in masked
    assert "560038" not in masked
    assert "98••••••10" in masked


def test_redact_for_llm_and_restore():
    out, tokens = redact_for_llm(
        "My name is Priya Nair, Flat B-204 Indiranagar, call 9876543210, pin 560038",
        known_names=["Priya Nair"],
    )
    assert "Priya Nair" not in out
    assert "9876543210" not in out
    assert "560038" not in out
    assert "B-204" not in out
    assert restore_tokens(out, tokens) == "My name is Priya Nair, Flat B-204 Indiranagar, call 9876543210, pin 560038"


def test_stop_abuse_promise_and_language_detection():
    assert is_stop_request("STOP") is True
    assert is_stop_request("Please stop messaging me") is True
    assert is_stop_request("Near bus stop MG Road") is False
    assert is_stop_request("Stop messaging me, useless idiots") is True  # abuse still takes priority in policy

    assert looks_abusive("Useless idiots, stop wasting my time") is True
    assert looks_abusive("bekar service hai dimaag mat khao") is True
    assert looks_abusive("Deliver tomorrow please") is False

    assert asks_for_promise("I am free tomorrow morning") is False
    assert asks_for_promise("Give me 20% discount or instant refund") is True

    assert detect_language("Deliver tomorrow evening") == "en"
    assert detect_language("Kal subah bhejo bhai") == "hinglish"
    assert detect_language("कल सुबह डिलीवरी कर दीजिए") == "hi"
    assert detect_language("நாளை காலை அனுப்புங்கள்") == "ta"

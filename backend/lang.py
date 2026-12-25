"""Language detection, STOP, abuse, and promise-guard heuristics."""

from __future__ import annotations

import re

SUPPORTED_LANGUAGES = ["en", "hi", "ta", "hinglish"]

TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

HINGLISH_MARKERS = {
    "nahi", "nahin", "hai", "hain", "hoon", "kya", "kaun", "kab", "kahan", "kyun", "matlab",
    "aap", "tum", "main", "mera", "meri", "mujhe", "bhai", "yaar", "karo", "kardo", "bhejo",
    "aaj", "kal", "parso", "subah", "shaam", "dopahar", "thik", "theek", "acha", "accha",
    "pagal", "bekar", "rukja", "mat", "bhej", "galat", "pata", "paas", "chahiye", "wapas",
    "haan", "sahi", "kripya", "dobara", "abhi", "paise", "nakad", "tayar", "tayyar", "rahega",
}

_SHORT_LATIN_ACK_RE = re.compile(r"^[\s\W]*(stop|ok|yes|no|cancel|discount|refund)[\s\W]*$", re.IGNORECASE)

STOP_PATTERNS = [
    re.compile(r"^(?:please\s+)?stop[.!,\s]*$", re.IGNORECASE),
    re.compile(r"(?:^|[\s,।.!])STOP(?=$|[\s,.!।])"),
    re.compile(r"\bstop\s+(?:messaging|texting|calling|contacting|sending|this|now|it)\b", re.IGNORECASE),
    re.compile(r"\bunsubscribe\b", re.IGNORECASE),
    re.compile(r"\bopt[\s-]?out\b", re.IGNORECASE),
    re.compile(r"\bdo\s*not\s*(?:message|contact|text|call)\b", re.IGNORECASE),
    re.compile(r"\bdon'?t\s*(?:message|contact|text|call)\b", re.IGNORECASE),
    re.compile(r"\bno\s+more\s+(?:messages|calls|texts|whatsapp)\b", re.IGNORECASE),
    re.compile(r"\bmessage\s+mat\s+(?:karo|bhejo)\b", re.IGNORECASE),
    re.compile(r"\bmsg\s+mat\s+(?:karo|bhejo)\b", re.IGNORECASE),
    re.compile(r"\b(?:messages?|calls?)\s+band\s+karo\b", re.IGNORECASE),
    re.compile(r"\bstop\s+bhejna\b", re.IGNORECASE),
    re.compile(r"\bbhejna\s+band\s+karo\b", re.IGNORECASE),
    re.compile(r"\bcontact\s+mat\s+karo\b", re.IGNORECASE),
    re.compile(r"^(?:स्टॉप|रुक(?:ो|ना)?)[.!,\s]*$"),
    re.compile(r"(?:संदेश|मैसेज|व्हाट्सएप|कॉल).{0,20}(?:बंद\s*करो|बंद\s*करें|मत)"),
    re.compile(r"^(?:நிறுத்து|நிறுத்துங்கள்)[.!,\s]*$"),
    re.compile(r"(?:மெசேஜ்|தொடர்பு).{0,25}(?:வேண்டாம்|நிறுத்து)"),
]

ABUSE_EN_RE = re.compile(
    r"\b(?:idiots?|useless|stupid|nonsense|bastards?|assholes?|scammers?|fraudsters?|fuck(?:ing|ers?)?|bullshit|shut\s*up|go\s+to\s+hell|worst\s+company)\b",
    re.IGNORECASE,
)
ABUSE_MULTI = [
    "pagal", "bewakoof", "bakwas", "bekaar", "bekar", "dimaag mat khao", "dimag mat khao", "gadha",
    "harami", "kamina", "chutiya", "bakwaas",
    "उल्लू", "बेकार", "पागल", "मूर्ख", "बकवास", "धोखेबाज", "कमीने", "परेशान मत करो",
    "முட்டாள்", "பயனற்றவர்கள்", "அருவருப்பான", "தொல்லை",
]

PROMISE_EN_RE = re.compile(
    r"\b(?:discounts?|refunds?|cashback|coupons?|waive|waiver|compensation|free\s+(?:delivery|shipping|item|order|gift|of\s+cost)|for\s+free|freebie)\b",
    re.IGNORECASE,
)
PROMISE_MULTI = [
    "muft", "chhoot", "choot", "kam karo", "kam kar do", "price kam", "paise wapas",
    "छूट", "रिफ़ंड", "रिफंड", "मुफ़्त", "मुफ्त", "कम करो", "कैशबैक",
    "தள்ளுபடி", "ரிஃபண்ட்", "இலவசம்", "இலவச",
]

SLOT_LABELS = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
}


def normalize_language(value: str | None) -> str | None:
    v = str(value or "").lower()
    if v in ("hinglish", "hin", "hindi-english"):
        return "hinglish"
    if v.startswith("hi"):
        return "hi"
    if v.startswith("ta"):
        return "ta"
    if v.startswith("en"):
        return "en"
    return None


def detect_language(text: str | None, preferred: str | None = None) -> str:
    sample = str(text or "")
    if TAMIL_RE.search(sample):
        return "ta"
    if DEVANAGARI_RE.search(sample):
        return "hi"
    pref = normalize_language(preferred)
    latin = sample.lower()
    words = [w for w in re.sub(r"[^a-z\s]", " ", latin).split() if w]
    hits = sum(1 for w in words if w in HINGLISH_MARKERS)
    if hits >= 1:
        return "hinglish"
    if pref == "hinglish" and words and _SHORT_LATIN_ACK_RE.match(sample):
        return "hinglish"
    if pref and pref in SUPPORTED_LANGUAGES:
        return pref
    return "en"


def is_stop_request(text: str | None) -> bool:
    t = str(text or "").strip()
    if not t:
        return False
    return any(p.search(t) for p in STOP_PATTERNS)


def looks_abusive(text: str | None) -> bool:
    t = str(text or "").lower()
    if ABUSE_EN_RE.search(t):
        return True
    return any(w in t for w in ABUSE_MULTI)


def asks_for_promise(text: str | None) -> bool:
    t = str(text or "").lower()
    if PROMISE_EN_RE.search(t):
        return True
    return any(w in t for w in PROMISE_MULTI)


def slot_from_text(text: str | None) -> str | None:
    t = str(text or "").lower()
    if any(w in t for w in ("morning", "subah", "subha", "सुबह", "காலை")):
        return "morning"
    if any(w in t for w in ("afternoon", "dopahar", "dopaher", "दोपहर", "மதியம்", "noon")):
        return "afternoon"
    if any(w in t for w in ("evening", "shaam", "sham", "शाम", "மாலை", "raat", "night")):
        return "evening"
    return None


def slot_label(slot: str, lang: str) -> str:
    return SLOT_LABELS.get(lang, {}).get(slot) or SLOT_LABELS["en"].get(slot) or slot

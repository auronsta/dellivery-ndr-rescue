"""Language detection, STOP, abuse, and promise-guard heuristics."""

from __future__ import annotations

import re
import unicodedata

SUPPORTED_LANGUAGES = ["en", "hi", "ta", "hinglish"]

TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

HINGLISH_MARKERS = {
    "nahi", "nahin", "hai", "hain", "hoon", "kya", "kaun", "kab", "kahan", "kyun", "matlab",
    "aap", "tum", "mera", "meri", "mujhe", "bhai", "yaar", "karo", "kardo", "bhejo",
    "aaj", "kal", "parso", "subah", "shaam", "dopahar", "thik", "theek", "acha", "accha",
    "pagal", "bekar", "rukja", "mat", "bhej", "galat", "pata", "paas", "chahiye", "wapas",
    "haan", "sahi", "kripya", "dobara", "abhi", "paise", "nakad", "tayar", "tayyar", "rahega",
    "chalo", "karde", "batao", "mein", "baat", "karna",
}

_MAIN_HINGLISH_RE = re.compile(
    r"\bmain\s+(?:nahi|nahin|kal|aaj|parso|subah|shaam|dopahar|ghar|office|abhi|cancel|return|prepaid|pay|order|kar|bhej|raha|rahi|hoon|ise|ye|yeh)\b",
    re.IGNORECASE,
)

_EXPLICIT_EN_RE = re.compile(
    r"\b(?:speak|talk|reply|chat|write|switch|message|continue)\s+(?:to\s+me\s+)?(?:in\s+)?english\b|\bin\s+english\b|इंग्लिश\s*में|ஆங்கிலத்தில்",
    re.IGNORECASE,
)
_EXPLICIT_HI_RE = re.compile(
    r"\b(?:hindi\s+mein|in\s+hindi|hindi\s+please)\b|हिंदी\s*में",
    re.IGNORECASE,
)
_EXPLICIT_TA_RE = re.compile(
    r"\b(?:tamil\s+(?:la|mein|please)|in\s+tamil)\b|தமிழில்",
    re.IGNORECASE,
)

_LOCATION_STOP_RE = re.compile(
    r"\b(?:bus|auto|truck|metro|taxi|cab|train|tram|pit|full|non|door|doorstep)\s+stop\b",
    re.IGNORECASE,
)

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


_INVISIBLE_RE = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2060\uFEFF]")
_UNICODE_SPACE_RE = re.compile(r"[\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]")


def _nfc(text: str | None) -> str:
    cleaned = _UNICODE_SPACE_RE.sub(" ", _INVISIBLE_RE.sub("", str(text or "")))
    return unicodedata.normalize("NFC", cleaned)


def detect_language(text: str | None, preferred: str | None = None) -> str:
    sample = _nfc(text)
    if _EXPLICIT_EN_RE.search(sample):
        return "en"
    if _EXPLICIT_TA_RE.search(sample):
        return "ta"
    if _EXPLICIT_HI_RE.search(sample):
        return "hi" if DEVANAGARI_RE.search(sample) else "hinglish"
    if TAMIL_RE.search(sample):
        return "ta"
    if DEVANAGARI_RE.search(sample):
        return "hi"
    pref = normalize_language(preferred)
    latin = sample.lower()
    words = [w for w in re.sub(r"[^a-z\s]", " ", latin).split() if w]
    hits = sum(1 for w in words if w in HINGLISH_MARKERS)
    if hits >= 1 or _MAIN_HINGLISH_RE.search(sample):
        return "hinglish"
    if pref == "hinglish" and words and _SHORT_LATIN_ACK_RE.match(sample):
        return "hinglish"
    # Allow mid-conversation switch back to English on a clear multi-word English utterance
    if pref in ("hi", "ta") and len(words) >= 3 and not _SHORT_LATIN_ACK_RE.match(sample):
        return "en"
    if pref and pref in SUPPORTED_LANGUAGES:
        return pref
    return "en"


def is_stop_request(text: str | None) -> bool:
    t = _nfc(text).strip()
    if not t:
        return False
    cleaned = _LOCATION_STOP_RE.sub(" ", t)
    return any(p.search(cleaned) for p in STOP_PATTERNS)


def looks_abusive(text: str | None) -> bool:
    t = _nfc(text).lower()
    if ABUSE_EN_RE.search(t):
        return True
    return any(w in t for w in ABUSE_MULTI)


def asks_for_promise(text: str | None) -> bool:
    t = _nfc(text).lower()
    if PROMISE_EN_RE.search(t):
        return True
    return any(w in t for w in PROMISE_MULTI)


def slot_from_text(text: str | None) -> str | None:
    t = _nfc(text).lower()
    if re.search(r"\b(?:morning|subah|subha|mrng)\b|सुबह|காலை", t):
        return "morning"
    if re.search(r"\b(?:afternoon|dopahar|dopaher|noon)\b|दोपहर|மதியம்", t):
        return "afternoon"
    if re.search(r"\b(?:evening|shaam|sham|raat|night)\b|शाम|மாலை", t):
        return "evening"
    # Clock times without midnight/early-AM hallucination
    if re.search(r"\b(?:[6-9]|1[0-1])(?::\d{2})?\s*a\.?m\.?\b", t) or re.search(r"\b(?:0?[6-9]|1[01]):\d{2}\b", t):
        return "morning"
    if re.search(r"\b(?:12(?::\d{2})?\s*p\.?m\.?|[1-4](?::\d{2})?\s*p\.?m\.?)\b", t) or re.search(r"\b1[2-6]:\d{2}\b", t):
        return "afternoon"
    if re.search(r"\b(?:[5-9](?::\d{2})?\s*p\.?m\.?)\b", t) or re.search(r"\b(?:1[7-9]|2[01]):\d{2}\b", t):
        return "evening"
    return None


def slot_label(slot: str, lang: str) -> str:
    return SLOT_LABELS.get(lang, {}).get(slot) or SLOT_LABELS["en"].get(slot) or slot

"""IST date/time helpers enforcing TMS re-attempt windows (today..today+3, no Sundays)."""

from __future__ import annotations

import re
from datetime import date as dt_date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

_WEEKDAYS_BY_LANG = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hi": ["सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि", "रवि"],
    "ta": ["திங்", "செவ்", "புத", "வியா", "வெள்", "சனி", "ஞாயி"],
}
_MONTHS_BY_LANG = {
    "en": ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hinglish": ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["", "जन॰", "फ़र॰", "मार्च", "अप्रैल", "मई", "जून", "जुल॰", "अग॰", "सित॰", "अक्तू॰", "नव॰", "दिस॰"],
    "ta": ["", "ஜன.", "பிப்.", "மார்.", "ஏப்.", "மே", "ஜூன்", "ஜூலை", "ஆக.", "செப்.", "அக்.", "நவ.", "டிச."],
}


def now_iso(dt: datetime | None = None) -> str:
    current = dt or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def ist_ymd(dt: datetime | None = None) -> str:
    current = dt or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(IST).strftime("%Y-%m-%d")


def add_days(ymd: str, days: int) -> str:
    return (dt_date.fromisoformat(ymd) + timedelta(days=days)).isoformat()


def day_of_week(ymd: str) -> int:
    """Return JS-compatible weekday integer: 0 = Sunday, 1 = Monday ... 6 = Saturday."""
    py_wd = dt_date.fromisoformat(ymd).weekday()  # 0=Mon..6=Sun
    return (py_wd + 1) % 7


def is_sunday(ymd: str) -> bool:
    return day_of_week(ymd) == 0


def is_valid_reattempt_date(ymd: str, today: str | None = None) -> bool:
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(ymd or "")):
        return False
    today_ymd = today or ist_ymd()
    try:
        diff = (dt_date.fromisoformat(ymd) - dt_date.fromisoformat(today_ymd)).days
    except ValueError:
        return False
    if diff < 0 or diff > 3:
        return False
    return not is_sunday(ymd)


def valid_reattempt_dates(today: str | None = None) -> list[str]:
    today_ymd = today or ist_ymd()
    out: list[str] = []
    for i in range(4):
        d = add_days(today_ymd, i)
        if not is_sunday(d):
            out.append(d)
    return out


def nearest_valid_date(offset: int, today: str | None = None) -> str | None:
    today_ymd = today or ist_ymd()
    candidates = valid_reattempt_dates(today_ymd)
    wanted = add_days(today_ymd, offset)
    after = [c for c in candidates if c >= wanted]
    if after:
        return after[0]
    before = [c for c in candidates if c < wanted]
    return before[-1] if before else None


def format_date_human(ymd: str | None, lang: str = "en") -> str:
    if not ymd:
        return ""
    try:
        d = dt_date.fromisoformat(ymd)
    except ValueError:
        return ymd
    key = lang if lang in _WEEKDAYS_BY_LANG else "en"
    wd = _WEEKDAYS_BY_LANG[key][d.weekday()]
    mon = _MONTHS_BY_LANG[key][d.month]
    return f"{wd}, {d.day} {mon}"


def minutes_between(start_iso: str, end_iso: str | None = None) -> float:
    end = parse_iso(end_iso or now_iso())
    start = parse_iso(start_iso)
    return (end - start).total_seconds() / 60.0


def median(values: list[float]) -> float | None:
    nums = sorted(v for v in values if isinstance(v, (int, float)))
    if not nums:
        return None
    mid = len(nums) // 2
    if len(nums) % 2:
        return float(nums[mid])
    return (nums[mid - 1] + nums[mid]) / 2.0

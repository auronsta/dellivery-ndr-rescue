"""Derived operational KPI metrics from raw DB aggregations."""

from __future__ import annotations

from typing import Any

from backend.time_utils import median


def with_derived(m: dict[str, Any]) -> dict[str, Any]:
    contacted = int(m.get("contacted") or 0)
    rescued = int(m.get("rescued") or 0)
    cost_paise = float(m.get("cost_paise") or 0)
    return {
        "total": int(m.get("total") or 0),
        "contacted": contacted,
        "resolved": int(m.get("resolved") or 0),
        "rescued": rescued,
        "open": int(m.get("open") or 0),
        "rto": int(m.get("rto") or 0),
        "opted_out": int(m.get("opted_out") or 0),
        "closed_abuse": int(m.get("closed_abuse") or 0),
        "rescue_rate": (rescued / contacted) if contacted else 0,
        "resolve_rate": (int(m.get("resolved") or 0) / contacted) if contacted else 0,
        "median_resolve_minutes": median(m.get("resolve_minutes") or []),
        "cost_paise": round(cost_paise),
        "llm_calls": int(m.get("llm_calls") or 0),
        "llm_tokens": int(m.get("llm_tokens") or 0),
        "cost_per_rescued_inr": (cost_paise / 100.0 / rescued) if rescued else None,
        "by_reason": m.get("by_reason") or [],
        "by_language": m.get("by_language") or [],
        "by_status": m.get("by_status") or [],
        "outcomes": m.get("outcomes") or [],
    }

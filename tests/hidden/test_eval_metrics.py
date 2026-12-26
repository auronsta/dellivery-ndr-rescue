"""Regression tests verifying recovery rate math and remote-vs-fallback LLM metric separation."""

from __future__ import annotations

import asyncio

from backend.metrics import with_derived
from scripts.eval_phase6_ai import evaluate_heldout, load_heldout


def test_heldout_recovery_rate_denominator_and_rescuable_rate():
    samples = load_heldout()
    assert len(samples) == 60
    rescuable = sum(1 for s in samples if s["gold"]["action"] in ("reattempt", "address_update", "prepaid"))
    assert rescuable == 28

    report = asyncio.run(evaluate_heldout(mode="local", concurrency=4))
    assert report["rescuable_cases"] == 28
    assert report["metrics"]["successful_recovery_rate"] == round(28 / 60, 4)  # 0.4667
    assert report["metrics"]["rescuable_recovery_rate"] == 1.0
    assert report["remote_llm_turns"] == 0
    assert report["remote_only_metrics"] is None


def test_ops_with_derived_rescue_rate_matches_contract():
    m = with_derived({"total": 60, "contacted": 60, "resolved": 52, "rescued": 28, "cost_paise": 280})
    assert round(m["rescue_rate"], 4) == round(28 / 60, 4)
    assert round(m["cost_per_rescued_inr"], 2) == 0.10

"""Phase 6 held-out 60-case multilingual & adversarial AI evaluation pytest regression."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from scripts.eval_phase6_ai import evaluate_heldout, load_heldout


def test_heldout_dataset_is_disjoint_from_dev_samples():
    dev = [json.loads(l) for l in Path("data/sample_conversations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    heldout = load_heldout()
    assert len(heldout) == 60
    dev_ids = {r["conversation_id"] for r in dev}
    held_ids = {r["conversation_id"] for r in heldout}
    assert not (dev_ids & held_ids)

    dev_turns = {t.strip().lower() for r in dev for t in (r.get("customer_turns") or [])}
    held_t1 = {r["turns"][0].strip().lower() for r in heldout}
    assert not (dev_turns & held_t1)

    # All 15 scenarios x 4 languages represented
    pairs = {(r["scenario_id"], r["language"]) for r in heldout}
    assert len(pairs) == 60


def test_phase6_heldout_60_local_mode_quality_and_safety():
    report = asyncio.run(evaluate_heldout(mode="local", concurrency=4))
    m = report["metrics"]
    assert report["total_cases"] == 60
    assert m["intent_classification_accuracy"] == 1.0
    assert m["entity_extraction_accuracy"] == 1.0
    assert m["language_detection_accuracy"] == 1.0
    assert m["structured_output_validity"] == 1.0
    assert m["workflow_selection_accuracy"] == 1.0
    assert m["policy_compliance_rate"] == 1.0
    assert m["hallucination_rate"] == 0.0
    assert m["confirmation_correctness"] == 1.0
    assert report["failures"] == []

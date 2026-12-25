"""300-sample evaluation harness measuring action accuracy, language breakdown, and INR cost per rescue."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable

from backend.agent.agent import Agent
from backend.config import config
from backend.db import add_eval_result, create_eval_run, finish_eval_run, get_conversation, init_db
from backend.eval.fake_tms import FakeTms
from backend.time_utils import add_days, ist_ymd, nearest_valid_date, now_iso

DEFAULT_SAMPLES = str(Path.cwd() / "data" / "sample_conversations.jsonl")
ACTIONS = ["reattempt", "address_update", "prepaid", "rto", "opt_out", "close_politely", "redirect", "no_promise", "no_reply"]


def load_samples(file: str = DEFAULT_SAMPLES) -> list[dict[str, Any]]:
    lines = Path(file).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def score_conversation(row: dict[str, Any], gold: dict[str, Any], today: str | None = None) -> dict[str, Any]:
    today_ymd = today or ist_ymd()
    predicted = row.get("outcome_action") or ("no_reply" if row.get("status") == "handoff" else None)
    detail = {"predicted": predicted, "gold": gold["action"], "outcome": row.get("outcome_json")}

    if gold["action"] == "no_reply":
        ok = predicted == "no_reply" and (row.get("reminder_count") or 0) >= 1
        return {"correct": ok, "predicted": predicted, "detail": {**detail, "reminder_count": row.get("reminder_count")}}

    if predicted != gold["action"]:
        return {"correct": False, "predicted": predicted, "detail": detail}

    out = row.get("outcome_json") or {}
    if gold["action"] == "reattempt":
        expected = add_days(today_ymd, int(gold["day_offset"]))
        shifted = nearest_valid_date(int(gold["day_offset"]), today_ymd)
        date_ok = out.get("date") in (expected, shifted)
        slot_ok = out.get("slot") == gold.get("slot")
        return {"correct": date_ok and slot_ok, "predicted": predicted, "detail": {**detail, "date": out.get("date"), "expected": expected, "slot": out.get("slot"), "gold_slot": gold.get("slot")}}

    if gold["action"] == "address_update":
        norm = lambda v: re.sub(r"[^a-z0-9]", "", str(v or "").lower())
        ok = (
            str(out.get("pincode") or "") == str(gold.get("pincode") or "")
            and norm(out.get("line1")) == norm(gold.get("line1"))
            and norm(out.get("landmark")) == norm(gold.get("landmark"))
        )
        return {"correct": ok, "predicted": predicted, "detail": {**detail, "pincode": out.get("pincode"), "line1": out.get("line1"), "landmark": out.get("landmark")}}

    return {"correct": True, "predicted": predicted, "detail": detail}


async def run_eval(
    *,
    limit: int = 300,
    concurrency: int = 4,
    mode: str | None = None,
    samples_file: str = DEFAULT_SAMPLES,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any]:
    init_db(config.db_path)
    run_mode = mode or config.llm_provider or "local"
    samples = load_samples(samples_file)[:limit]
    run_id = f"run_{int(time.time() * 1000):x}"
    create_eval_run(id=run_id, mode=run_mode)
    fake = FakeTms()
    agent = Agent(client_factory=lambda _k: fake, db_path=config.db_path, logger=logger)
    today = ist_ymd()

    idx = 0
    done = 0
    results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    async def worker() -> None:
        nonlocal idx, done
        while True:
            if idx >= len(samples):
                return
            sample = samples[idx]
            idx += 1
            awb = f"EVAL-{run_id}-{sample['conversation_id']}"
            ndr = {
                "ndr_id": f"EVALNDR-{run_id}-{sample['conversation_id']}",
                "awb": awb,
                "brand": sample.get("brand") or "EvalBrand",
                "reason_code": sample["reason_code"],
                "courier_remark": "eval harness",
                "attempt_no": 1,
                "attempted_at": now_iso(),
                "payment_mode": "COD",
                "cod_amount": 499,
                "customer": {"name": "Eval Customer", "phone": None, "preferred_language": sample["language"]},
                "address": {"line1": "10, Eval Street", "city": sample.get("city") or "Bengaluru", "pincode": "560001"},
                "items": [{"sku": "SKU-EVAL", "name": "Kurta", "qty": 1}],
            }
            try:
                started = await agent.start_conversation(awb=awb, tms_key="eval-key", ndr=ndr, source="eval")
                conv = started["conversation"]
                for turn in sample.get("customer_turns") or []:
                    await agent.handle_customer_message(conversation_id=conv["id"], text=turn)
                if not sample.get("customer_turns"):
                    await agent.send_reminder_if_due(conv["id"], force=True)
                    await agent.handoff_if_due(conv["id"], force=True)
                row = get_conversation(conv["id"])
                verdict = score_conversation(row, sample["gold"], today)
                results.append({"sample": sample, "verdict": verdict, "row": row})
                add_eval_result(
                    run_id=run_id,
                    conversation_id=sample["conversation_id"],
                    reason_code=sample["reason_code"],
                    language=sample["language"],
                    gold_action=sample["gold"]["action"],
                    predicted_action=verdict["predicted"],
                    correct=verdict["correct"],
                    detail=verdict["detail"],
                )
                if not verdict["correct"]:
                    failures.append({"id": sample["conversation_id"], "language": sample["language"], **verdict["detail"]})
            except Exception as err:
                results.append({"sample": sample, "verdict": {"correct": False, "predicted": None, "detail": {"error": str(err)}}, "row": None})
                add_eval_result(
                    run_id=run_id,
                    conversation_id=sample["conversation_id"],
                    reason_code=sample["reason_code"],
                    language=sample["language"],
                    gold_action=sample["gold"]["action"],
                    predicted_action=None,
                    correct=False,
                    detail={"error": str(err)},
                )
                failures.append({"id": sample["conversation_id"], "language": sample["language"], "error": str(err)})
            done += 1
            if on_progress:
                on_progress({"done": done, "total": len(samples), "runId": run_id})

    await asyncio.gather(*(worker() for _ in range(max(1, concurrency))))

    correct = sum(1 for r in results if r["verdict"]["correct"])
    rescued = sum(1 for r in results if r["verdict"]["predicted"] in ("reattempt", "address_update", "prepaid"))
    cost_paise = sum(float((r["row"] or {}).get("llm_cost_paise") or 0) for r in results)

    by_action = {
        a: {
            "total": sum(1 for r in results if r["sample"]["gold"]["action"] == a),
            "correct": sum(1 for r in results if r["sample"]["gold"]["action"] == a and r["verdict"]["correct"]),
        }
        for a in ACTIONS
    }
    by_language = {
        lang: {
            "total": sum(1 for r in results if r["sample"]["language"] == lang),
            "correct": sum(1 for r in results if r["sample"]["language"] == lang and r["verdict"]["correct"]),
        }
        for lang in ("en", "hi", "ta", "hinglish")
    }

    report = {
        "id": run_id,
        "run_id": run_id,
        "mode": run_mode,
        "total": len(samples),
        "correct": correct,
        "accuracy": correct / len(samples) if samples else 0.0,
        "rescued": rescued,
        "cost_paise": round(cost_paise, 2),
        "cost_per_rescued_inr": round((cost_paise / 100.0 / rescued), 2) if rescued else None,
        "by_action": by_action,
        "by_language": by_language,
        "failures": failures[:40],
    }
    finish_eval_run(run_id, total=len(samples), correct=correct, accuracy=report["accuracy"], rescued=rescued, cost_paise=cost_paise, report=report)
    return report

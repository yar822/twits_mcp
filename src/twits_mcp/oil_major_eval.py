"""Explicit live evaluation on frozen manual labels; never sends labels to model."""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import timedelta
from pathlib import Path

from .config import load_settings
from .oil_major import OilMajorJudge, RequestBudget, PROMPT_VERSION, redact_prices
from .storage import parse_utc


def case_payload(case: dict, number: int) -> dict:
    at = parse_utc(case["ts"])
    return {"instrument": "BRN1!", "as_of": case["ts"],
        "current_update": {"id": str(10000 + number), "ts": case["ts"], "text": redact_prices(case["text"])},
        "prior_updates": [{"id": str(9000 + i), "ts": (at - timedelta(minutes=len(case["prior"]) - i)).isoformat(), "text": redact_prices(text)} for i, text in enumerate(case["prior"])],
        "context_hours": 72, "context_truncated": False}


async def evaluate(cases: list[dict], judge: OilMajorJudge, repeats: int = 2):
    budget = RequestBudget(judge.config)
    async def one(case: dict, number: int, repeat: int):
        payload = case_payload(case, number)
        try:
            result = await judge.judge(payload, budget, use_cache=False)
        except Exception as exc:
            result = {"major": None, "error": str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__}
        optional = {key: result.get(field) == case[key] for key, field in [
            ("expected_credibility", "credibility"), ("expected_status", "claim_status"),
            ("expected_novelty", "novelty")] if key in case}
        return {"case_id": case["case_id"], "split": case["split"], "kind": case["kind"],
            "repeat": repeat, "expected_major": case["expected_major"], "correct": result["major"] == case["expected_major"],
            "optional_checks": optional, "result": result, "payload": payload}
    rows = await asyncio.gather(*(one(case, i, repeat) for i, case in enumerate(cases) for repeat in range(repeats)))
    unstable = [case["case_id"] for case in cases if len({r["result"]["major"] for r in rows
        if r["case_id"] == case["case_id"] and r["result"]["major"] is not None}) > 1]
    return {"prompt_version": PROMPT_VERSION, "prompt_hash": judge.prompt_hash, "model": judge.config.model,
        "cases": len(cases), "independent_passes": repeats, "calls": budget.calls, "cost_usd": round(budget.cost, 6),
        "correct_judgments": sum(r["correct"] for r in rows), "total_judgments": len(rows),
        "pending_or_errors": sum(r["result"]["major"] is None for r in rows),
        "unmetered_failure_reserve_usd": round(budget.reserved, 6),
        "incomplete_cases": sorted({r["case_id"] for r in rows if r["result"]["major"] is None}),
        "unstable_cases": unstable, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Explicitly authorize API calls for this finite evaluation")
    parser.add_argument("--split", choices=["calibration", "holdout", "all"], default="calibration")
    parser.add_argument("--repeats", type=int, choices=[1, 2, 3], default=2)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fixture", type=Path, help="Optional frozen review fixture")
    args = parser.parse_args()
    if not args.live:
        parser.error("--live is required; this evaluation uses paid API requests")
    settings = load_settings()
    fixture = args.fixture or settings.project_root / "tests/fixtures/oil_major_review.json"
    cases = json.loads(fixture.read_text(encoding="utf-8"))
    cases = [c for c in cases if args.split == "all" or c["split"] == args.split]
    judge = OilMajorJudge(settings.database_path.with_name("oil_major.sqlite3"))
    report = asyncio.run(evaluate(cases, judge, args.repeats))
    output = args.output or settings.project_root / f"research/major/newsflow_review/oil_major_{args.split}_{PROMPT_VERSION}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    for row in report["rows"]:
        if not row["correct"] or not all(row["optional_checks"].values()):
            print("DISAGREEMENT", row["case_id"], row["repeat"], json.dumps(row["result"], ensure_ascii=False))


if __name__ == "__main__":
    main()

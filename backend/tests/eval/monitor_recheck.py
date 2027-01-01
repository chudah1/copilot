"""Recheck supplied monitoring events, without retrieval, decomposition or a judge.

From backend: python -m tests.eval.monitor_recheck CASES REPORT [--workers 4] [--live]
Use an ignored report folder for synthetic data. By default only exact recorded
requests are accepted. --live pays for missing requests and resumes in the same
folder; use a fresh folder for an independent draw.
"""
import argparse
import asyncio
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path

import openai

from app.config import settings
from tests.eval.monitor_runner import evaluate_alert
from tests.eval.reasoning_journey import _write, recorded_client
from app.services.evidence_alert import is_analyst_forecast


def normalize(case):
    """Keep labels outside the input, preserving legacy profiles and summaries."""
    if "input" in case:
        return {
            "id": case["id"], "input": case["input"],
            "investor_profile": case.get("investor_profile"),
            "expected_severity": case["expected_severity"],
            "expected_direction": case.get("expected_direction"),
        }
    inp = {key: case[key] for key in (
        "ticker", "name", "sector", "why_own_it", "must_remain_true",
        "what_would_change_my_mind", "event_description",
    )}
    inp["company_name"] = inp["name"]
    return {
        "id": case["ticker"], "input": inp,
        "expected_severity": case["expected"]["severity"],
        "expected_direction": case["expected"].get("direction"),
    }


async def evaluate(case, path, live):
    tape = json.loads(path.read_bytes()) if path.exists() else {}
    client = openai.AsyncOpenAI(api_key=settings.openai_api_key, max_retries=1) if live else None
    try:
        with recorded_client(tape, path, client) as requests:
            actual = await evaluate_alert({
                "input": case["input"], "investor_profile": case.get("investor_profile"),
            })
        forecast = is_analyst_forecast(case["input"]["event_description"])
        if actual is None or requests != ({} if forecast else {"chat": 1}):
            raise ValueError(f"Missing or unexpected model response for {case['id']}")
        direction = case["expected_direction"]
        return {
            "ticker": case["input"]["ticker"], "model_calls": requests["chat"], **actual,
            "expected_severity": case["expected_severity"], "expected_direction": direction,
            "severity_match": actual["actual_severity"] == case["expected_severity"],
            "direction_match": actual["actual_direction"] == direction if direction else None,
        }
    finally:
        if client:
            await client.close()


def worker(case, directory, live):
    key = sha256(case["id"].encode()).hexdigest()
    return asyncio.run(evaluate(case, directory / f"{key}.json", live))


def score(rows):
    urgent = "thesis_breaking"
    return {
        "cases": len(rows),
        "direct_severity": sum(r["severity_match"] for r in rows),
        "direction_scored": sum(r["direction_match"] is not None for r in rows),
        "direction": sum(r["direction_match"] is True for r in rows),
        "urgent_expected": sum(r["expected_severity"] == urgent for r in rows),
        "direct_urgent": sum(r["expected_severity"] == urgent and r["alert"] == urgent
                             and r["needs_review"] for r in rows),
        "direct_false_urgent": sum(r["expected_severity"] != urgent and
                                   (r["alert"] == urgent or r["needs_review"]) for r in rows),
        "missed_alerts": sum(r["expected_severity"] in {"warning", urgent} and not r["alert"]
                             for r in rows),
        "extra_alerts": sum(r["expected_severity"] in {"info", "skip"} and bool(r["alert"])
                            for r in rows),
    }


def main(args):
    if args.cases.resolve() == args.report.resolve():
        raise ValueError("Use a separate report path")
    raw = args.cases.read_bytes()
    digest = sha256(raw).hexdigest()
    cases = [normalize(case) for case in json.loads(raw)]
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Expected distinct, non-empty monitoring cases")
    if args.live and not settings.openai_api_key:
        raise ValueError("Live benchmark requires an OpenAI key")
    directory = args.report.parent / ("responses-" + digest[:16])
    directory.mkdir(exist_ok=True, parents=True)
    rows = {}
    # recorded_client patches process-wide SDK methods; never overlap cases in a process.
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = pool.map(worker, cases, [directory] * len(cases), [args.live] * len(cases))
        for case, row in zip(cases, results):
            rows[case["id"]] = row
            print(f"{len(rows)}/{len(cases)} complete", flush=True)
    scores = score(rows.values())
    _write(args.report, dict(sha256=digest, model=settings.openai_reasoning_model,
                             scores=scores, rows=rows))
    print(scores)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 6))
    parser.add_argument("--live", action="store_true")
    main(parser.parse_args())

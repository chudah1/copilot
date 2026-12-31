"""Repeat the frozen synthetic benchmark: python -m tests.eval.paired --live

One classifier and one decomposition per case. No LLM judge, embeddings,
market-data requests or delivery. The supplied events bypass retrieval.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from tests.eval.monitor_runner import alert_metrics, evaluate_alert
from tests.eval.outcomes import saved_rating
from tests.eval.runner import _run_decomposition


async def run_pairs(cases):
    slots = asyncio.Semaphore(4)
    saving = asyncio.Lock()

    async def one(case):
        inp = {k: case[k] for k in ("ticker", "name", "why_own_it", "must_remain_true",
                                    "what_would_change_my_mind")}
        news = {**inp, "sector": case["sector"], "company_name": inp["name"],
                "event_description": case["event_description"]}
        row = {"ticker": inp["ticker"]}
        async with slots:
            try:
                event = await asyncio.wait_for(evaluate_alert({"input": news}), 100)
                row.update(event or {"alert_error": "unavailable"})
            except Exception as exc:
                row["alert_error"] = type(exc).__name__
            try:
                response = await asyncio.wait_for(_run_decomposition({"id": inp["ticker"], "input": inp}), 145)
                if response:
                    async with saving:
                        row.update(await saved_rating(inp, response))
                    row["assessment"] = response.raw_output.get("assessment")
                else:
                    row["rating_error"] = "unavailable"
            except Exception as exc:
                row["rating_error"] = type(exc).__name__
        for key, expected in case["expected"].items():
            row["expected_" + key] = expected
            row[key + "_match"] = row.get("actual_" + key) == expected if expected else None
        print(json.dumps(row), flush=True)
        return row

    return await asyncio.gather(*(one(case) for case in cases))


def watch_coverage(rows):
    """Use frozen labels for denominators; include outages and drafts."""
    result = {}
    for level in ("high", "medium", "low"):
        group = [row for row in rows if row["expected_monitorability"] == level]
        result[level] = {
            "cases": len(group),
            "monitored": sum(bool(row.get("live_watches")) for row in group),
            "drafts": [row["ticker"] for row in group if row.get("status") == "draft"],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", required=True, action="store_true", help="Allow paid model calls")
    parser.parse_args()
    data = Path(__file__).with_name("monitor_pairs.json").read_bytes()
    rows = asyncio.run(run_pairs(json.loads(data)))
    print(json.dumps({"cases_sha256": hashlib.sha256(data).hexdigest(), **alert_metrics(rows),
                      "watch_coverage": watch_coverage(rows),
                      "saved_correct": sum(r["monitorability_match"] for r in rows),
                      "total": len(rows)}))
    if any("alert_error" in r or "rating_error" in r for r in rows):
        raise SystemExit(1)

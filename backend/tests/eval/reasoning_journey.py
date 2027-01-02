"""Follow synthetic cases through the daily job in disposable SQLite databases.

From backend (paid; use a fresh report folder for a new model run):
python -m tests.eval.reasoning_journey tests/eval/monitor_holdout.json tests/eval/results/run1/live.json --live

Repeat without --live in the same folder for a strict offline replay. --live
resumes incomplete recordings. The report filename does not select the tape.
For unseen cases append --fresh-against tests/eval/results/holdouts/*-50-input.json.
Only these input files are checked; this cannot detect paraphrases or company aliases.
These are invented scenarios, not market facts. Labels are only used for scoring.
The direct route skips matching and noise filtering. The daily route injects
one story at collection, uses real matching and persistence, then stops at the
outbox. A filtered story scores as skip. No external delivery is attempted.
"""
import argparse
import asyncio
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import openai
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.jobs import monitoring_run as job
from app.models import EmailOutbox, MonitoringEvent, Thesis, User
from app.services import decomposition, embeddings, evidence_chunking
from app.services.ai_utils import strip_code_fences
from app.services.matching_session import matching_session
from app.services.monitoring_review import review_monitoring_event
from app.services.reasoning.providers import OpenAIReasoningProvider
from app.services.reasoning.simple_cache import TTLCache
from tests.eval.monitor_runner import evaluate_alert
from tests.eval.outcomes import position


def _write(path, value):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


@contextmanager
def recorded_client(tape, path, client=None):
    """Replay at the SDK seam. A missing or failed call invalidates the run,
    even when the application normally falls back to a lexical match."""
    errors = []
    requests = Counter()

    async def respond(kind, kwargs):
        key = sha256(json.dumps([kind, kwargs], sort_keys=True).encode()).hexdigest()
        requests[kind] += 1
        if key not in tape and client is None:
            errors.append(f"missing {kind} response")
            raise RuntimeError(errors[-1])
        try:
            if key in tape:
                value = tape[key]
            else:
                if kind == "embeddings":
                    response = await client.embeddings.create(**kwargs)
                    value = [item.embedding for item in response.data]
                else:
                    response = await client.chat.completions.create(**kwargs)
                    value = response.choices[0].message.content
            if kind == "embeddings":
                if len(value) != len(kwargs["input"]) or not all(value):
                    raise ValueError("Invalid vectors")
            else:
                _validate_chat(value)
            if key not in tape:
                tape[key] = value
                _write(path, tape)
        except Exception as exc:
            errors.append(f"invalid {kind}: {type(exc).__name__}")
            raise
        if kind == "embeddings":
            return SimpleNamespace(data=[SimpleNamespace(embedding=v) for v in value])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=value))])

    sdk = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: respond("chat", kw))),
        embeddings=SimpleNamespace(create=lambda **kw: respond("embeddings", kw)),
    )
    with (patch.object(openai, "AsyncOpenAI", return_value=sdk),
          patch.object(embeddings, "AsyncOpenAI", return_value=sdk),
          patch.object(settings, "openai_api_key", "replay"),
          patch.object(settings, "anthropic_api_key", ""),
          patch.object(settings, "gemini_api_key", ""),
          patch.object(OpenAIReasoningProvider, "_cache", TTLCache(ttl_seconds=0))):
        try:
            yield requests
        finally:
            if errors:
                raise RuntimeError(f"Invalid model run: {errors[0]}")


def _validate_chat(value):
    parsed = json.loads(strip_code_fences(value))
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("Expected a non-empty JSON object")


async def daily_pass(factory, ctx, candidate):
    """Supply an item, not its signal, verdict or routing. Stop at the local outbox."""
    coverage = job.CoveragePassBuilder(thesis_id=ctx.thesis.id, holding_id=ctx.holding.id,
                                       run_id=str(uuid4()), triggered_by="monitoring_run")
    items = [candidate] if candidate else []
    coverage.record_source("news", candidates_returned=len(items))
    async def supply(**kwargs):
        return None, items

    with (matching_session(), patch.object(job, "collect_monitoring_sources", supply),
          patch.object(job, "_extract_proxy_tickers", return_value=[]),
          patch.object(evidence_chunking, "embed_text_map", AsyncMock(return_value={}))):
        outbox_id = await job._process_monitoring_thesis(
            ctx=ctx, ticker_data={}, session_factory=factory, coverage=coverage, now=coverage.started_at,
        )
    if coverage.classification.unavailable or not coverage.stage_counts:
        raise ValueError("Incomplete daily classification")
    async with factory() as db:
        state = await db.get(Thesis, ctx.thesis.id)
        queued = await db.get(EmailOutbox, outbox_id) if outbox_id else None
        events = list(await db.scalars(select(MonitoringEvent)))
        messages = list(await db.scalars(select(EmailOutbox)))
        if outbox_id and (not queued or queued.event_id not in {e.id for e in events}):
            raise AssertionError("Queue receipt without a saved event")
        return dict(stages=dict(coverage.stage_counts), saved=len(events), queued=len(messages),
                    needs_review=state.status == "needs_review",
                    severity=events[0].severity if events else "skip",
                    verdict=events[0].verdict if events else None,
                    alert=queued.payload["severity"] if queued else None)

async def journey(case, *, preferences=None):
    async with position(case) as (db, thesis, holding):
        if preferences is not None:
            user = await db.get(User, thesis.user_id)
            user.preferences = preferences
        with patch.object(decomposition, "embed_text_map", AsyncMock(return_value={})):
            outcome = await decomposition.generate_decomposition_for_thesis(db, thesis, holding)
            saved = outcome.decomposition
            if saved is None:
                raise ValueError("Decomposition was not persisted")
        await db.refresh(thesis)
        await db.refresh(saved)
        active = await decomposition._load_active_signals_with_claims(db, saved.id)
        ctx = job.MonitoringContext(job.ThesisSnapshot.capture(thesis), job._snapshot_holding(holding))
        await db.commit()
        factory = async_sessionmaker(db.bind, expire_on_commit=False)

        def item():
            if not case.get("event_description"):
                return None
            return {"event_type": "news_or_earnings_candidate",
                    "description": case["event_description"], "evidence": dict(case.get("evidence") or {})}

        first = await daily_pass(factory, ctx, item())
        repeat = await daily_pass(factory, ctx, item())
        if repeat["alert"] or any(first[k] != repeat[k] for k in ("saved", "queued", "needs_review")):
            raise AssertionError("Repeated evidence changed the decision or created a duplicate")
        if first["needs_review"]:
            await db.refresh(thesis)
            event = (await db.scalars(select(MonitoringEvent))).one()
            await review_monitoring_event(db, thesis=thesis, event=event, action="not_relevant", notes=None)
            await db.commit()
            ctx = job.MonitoringContext(job.ThesisSnapshot.capture(thesis), job._snapshot_holding(holding))
            reviewed = await daily_pass(factory, ctx, item())
            if (reviewed["alert"] or reviewed["needs_review"]
                    or any(first[k] != reviewed[k] for k in ("saved", "queued"))):
                raise AssertionError("Previously dismissed evidence reopened the decision")
        return dict(first, repeat_checked=True, reviewed_repeat_checked=first["needs_review"],
                    rating=saved.monitorability, active=len(active),
                    baseline_only=saved.last_error is not None, model=saved.model)


async def evaluate(case, tape_path, live):
    tape = json.loads(tape_path.read_bytes()) if tape_path.exists() else {}
    if live and not settings.openai_api_key:
        raise ValueError("Live benchmark requires an OpenAI key")
    client = openai.AsyncOpenAI(api_key=settings.openai_api_key, max_retries=1) if live else None
    try:
        with recorded_client(tape, tape_path, client) as requests:
            inp = {k: case.get(k) for k in ("ticker", "name", "why_own_it", "must_remain_true",
                                            "what_would_change_my_mind")}
            row = await journey(case)
            direct = await evaluate_alert({"input": dict(inp, company_name=case["name"],
                                                          sector=case["sector"],
                                                          event_description=case["event_description"])})
            if direct is None:
                raise ValueError("No classifier response")
            return dict(row, direct=direct, requests=dict(requests), tape_entries=len(tape))
    finally:
        if client:
            await client.close()

def score(cases, rows):
    if not cases or len(rows) != len(cases) or set(rows) != {c["ticker"] for c in cases}:
        raise ValueError("Incomplete or duplicate benchmark rows")
    counts = Counter()
    for case in cases:
        row = rows[case["ticker"]]
        expected = case["expected"]
        direct = row["direct"]
        urgent = expected["severity"] == "thesis_breaking"
        counts["cases"] += 1
        counts["baseline_only"] += row["baseline_only"]
        level = expected["monitorability"]
        counts["expected_" + level] += 1
        counts["active_" + level] += bool(row["active"] and not row["baseline_only"])
        counts["urgent_expected"] += urgent
        counts["direct_severity"] += expected["severity"] == direct["actual_severity"]
        counts["direction_scored"] += bool(expected["direction"])
        counts["direction"] += bool(expected["direction"] and expected["direction"] == direct["actual_direction"])
        counts["monitorability"] += row["rating"] == expected["monitorability"]
        counts["all_direct"] += (row["rating"] == expected["monitorability"]
                                 and expected["severity"] == direct["actual_severity"]
                                 and (not expected["direction"] or expected["direction"] == direct["actual_direction"]))
        counts["saved_severity"] += row["severity"] == expected["severity"]
        counts["missed_alerts"] += expected["severity"] in {"warning", "thesis_breaking"} and not row["alert"]
        counts["extra_alerts"] += expected["severity"] in {"info", "skip"} and bool(row["alert"])
        counts["saved"] += row["saved"]
        counts["queued"] += row["queued"]
        counts["repeat_checked"] += row["repeat_checked"]
        counts["reviewed_repeat_checked"] += row["reviewed_repeat_checked"]
        counts["reached_classification_stage"] += bool(row["stages"][job.STAGE_AFTER_NOISE_FILTER])
        for key, read in (("direct", direct), ("daily", row)):
            counts[key + "_urgent"] += urgent and read["alert"] == "thesis_breaking" and read["needs_review"]
            counts[key + "_false_urgent"] += not urgent and (read["alert"] == "thesis_breaking" or read["needs_review"])
    if not counts["reached_classification_stage"]:
        raise ValueError("No cases reached classification; inspect source and model configuration")
    return dict(counts)


def worker(case, directory, live):
    key = sha256(case["ticker"].encode()).hexdigest()
    return asyncio.run(evaluate(case, directory / f"{key}.json", live))


def check_fresh(cases, current, history):
    """Reject repeated companies or evidence before making any model calls."""
    seen = set()
    checked = {}

    def keys(case):
        for field in ("ticker", "name", "event_description"):
            value = " ".join(case[field].casefold().split())
            if not value:
                raise ValueError(f"Empty {field} in benchmark")
            yield field, value

    for path in history:
        if path.resolve() == current.resolve():
            continue  # the shell glob can include this batch
        raw = path.read_bytes()
        rows = json.loads(raw)
        checked[sha256(raw).hexdigest()] = len(rows)
        for row in rows:
            seen.update(keys(row))
    if not sum(checked.values()):
        raise ValueError("No earlier cases supplied for freshness check")
    for case in cases:
        for key in keys(case):
            if key in seen:
                raise ValueError(f"Repeated {key[0]} for {case['ticker']}")
            seen.add(key)
    return checked


def main(args):
    if args.cases.resolve() == args.report.resolve():
        raise ValueError("Use a separate report path; the input must stay frozen")
    raw = args.cases.read_bytes()
    digest = sha256(raw).hexdigest()
    cases = json.loads(raw)
    if not cases or len(cases) != len({c["ticker"] for c in cases}):
        raise ValueError("Expected distinct synthetic holdings")
    metadata = {}
    if args.fresh_against:
        metadata["fresh_against"] = check_fresh(cases, args.cases, args.fresh_against)
    directory = args.report.parent / ("responses-" + digest[:16])
    directory.mkdir(exist_ok=True, parents=True)
    rows = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for case, result in zip(cases, pool.map(worker, cases, [directory]*len(cases), [args.live]*len(cases))):
            rows[case["ticker"]] = result
            print(f"{len(rows)}/{len(cases)} complete", flush=True)
    totals = score(cases, rows)
    _write(args.report, dict(sha256=digest, scores=totals, rows=rows, **metadata))
    print(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--fresh-against", nargs="+", type=Path, metavar="INPUT",
                        help="Reject reused tickers, company names and evidence in these earlier inputs")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 7))
    main(parser.parse_args())

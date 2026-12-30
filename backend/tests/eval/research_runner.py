"""Run with python -m tests.eval.research_runner [--case ID] [--live]."""
import argparse
import asyncio
import json
from unittest.mock import patch

from app.config import settings
from app.schemas.research_idea import ResearchIdea
from app.services import idea_research
from tests.eval.research_cases import CASES, Case, Expected, Replay
from tests.eval.research_evidence import REGISTERED_NAMES, fixed_evidence


def _reply(replay: Replay) -> idea_research._Envelope:
    if replay.event_subjects is not None:
        return idea_research._Envelope.model_validate({
            "intent": {"kind": replay.kind, "metric": replay.metric},
            "idea": {"period": None, "companies": [
                {"ticker": ticker, "name": name, "subject": subject}
                for (ticker, name), subject in zip(replay.companies, replay.event_subjects, strict=True)
            ]},
        })
    return idea_research._Envelope.model_validate({
        "intent": {"kind": replay.kind, "metric": replay.metric},
        "idea": {
            "title": "How the business works",
            "explanation": replay.prose,
            "counterpoint": "Higher costs can reduce margins.",
            "companies": [
                {"ticker": ticker, "name": name, "role": "Supplier",
                 "connection": "It sells equipment.", "check": "How much demand comes from repeat orders?"}
                for ticker, name in replay.companies
            ],
        },
    })


def _urls(expect: Expected) -> set[str]:
    if expect.mode == "market":
        return {"https://www.alphavantage.co/documentation/#dailyadj"}
    if expect.news_url:
        return {expect.news_url}
    urls = set()
    for _, cik in expect.issuers:
        for year in expect.years:
            accession = f"{int(cik):010d}-{year % 100:02d}-000001"
            urls.add(f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                     f"{accession.replace('-', '')}/{accession}-index.htm")
    return urls


def grade_answer(expect: Expected, answer: ResearchIdea) -> list[str]:
    errors = []
    if answer.mode != expect.mode:
        errors.append("route")
    if (sorted((c.ticker, c.cik) for c in answer.companies) != sorted(expect.issuers)
            or any(REGISTERED_NAMES.get(c.cik) != c.name for c in answer.companies)):
        errors.append("issuer")
    if expect.sentences:
        # Comparisons can be returned in either order. Keep each number tied
        # to its issuer, metric and period; extra claims also fail.
        remaining = answer.explanation
        for sentence in expect.sentences:
            if sentence not in remaining:
                errors.append("answer")
                break
            remaining = remaining.replace(sentence, "", 1)
        else:
            if remaining.strip():
                errors.append("answer")
    if {s.url for s in answer.sources or []} != _urls(expect):
        errors.append("citations")
    if answer.checked_on != ("2025-06-20" if expect.sentences else None):
        errors.append("check_date")
    return errors


_INTENT = {"generated": "explanation", "filing": "filing", "market": "quote", "web": "event"}


async def evaluate(case: Case, *, live: bool = False) -> dict:
    if live and (case.offline_only or not settings.openai_api_key):
        raise ValueError("Live runs require a public case and OPENAI_API_KEY")
    provider = idea_research._openai
    replies: list[idea_research._Envelope | None] = []

    async def outline(prompt, system):
        # Leave a failed first attempt in place even if the retry succeeds.
        replies.append(None)
        reply = await provider(prompt, system) if live else _reply(case.replay)
        replies[-1] = reply
        return reply

    # Isolate each question, including retry and SEC caches. Pin one provider
    # so a fallback cannot mask a failed live run or spend a second API key.
    with (
        fixed_evidence(),
        patch.multiple(settings, openai_api_key=settings.openai_api_key if live else "offline",
                       anthropic_api_key=""),
        patch.object(idea_research, "_openai", outline),
    ):
        try:
            answer = await idea_research.explore_idea(case.question)
        except idea_research.UnsupportedIdea as exc:
            actual = "refused"
            last = replies[-1] if replies else None
            explicit = last and last.intent.kind == "unsupported" and last.idea is None
            correct = case.expect.refusal and (
                case.expect.refusal in str(exc) or (case.group == "ambiguity" and explicit)
            )
            errors = [] if correct else ["unexpected_refusal"]
        except Exception as exc:
            # Never persist prompts, provider response bodies or credentials.
            actual, errors = "error", [type(exc).__name__]
        else:
            actual, errors = answer.mode, grade_answer(case.expect, answer)

    result = {"id": case.id, "group": case.group, "expected": case.expect.mode,
              "actual": actual, "attempts": len(replies), "errors": errors}
    if live and replies and case.expect.mode in _INTENT:
        # No proposal to grade on a deterministic route. A failed attempt
        # still counts, even if a retry or server correction saves the answer.
        first = replies[0]
        result["intent_correct"] = bool(first and first.idea is not None and
                                        first.intent.kind == _INTENT[case.expect.mode] and
                                        first.intent.metric == case.expect.metric)
    return result


def _score(passes: list[bool]) -> dict:
    return {"passed": sum(passes), "total": len(passes)}


async def run(cases=CASES, *, live=False) -> dict:
    selected = [case for case in cases if not (live and case.offline_only)]
    if not selected:
        raise ValueError("No eligible questions for this mode")
    rows = [await evaluate(case, live=live) for case in selected]
    report = {
        "mode": "live_model_fixed_evidence" if live else "offline_replay",
        "overall": _score([not r["errors"] for r in rows]),
        "outline": {
            "zero_call_cases": sum(r["attempts"] == 0 for r in rows),
            "total_attempts": sum(r["attempts"] for r in rows),
        },
        "groups": {group: _score([not r["errors"] for r in rows if r["group"] == group])
                   for group in sorted({r["group"] for r in rows})},
        "cases": rows,
    }
    if live:
        report["model"] = settings.openai_fast_model
        report["first_intent"] = _score([r["intent_correct"] for r in rows if "intent_correct" in r])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use paid OpenAI outlines with fixed evidence")
    parser.add_argument("--case", choices=[case.id for case in CASES])
    args = parser.parse_args()
    cases = [case for case in CASES if not args.case or case.id == args.case]
    try:
        report = asyncio.run(run(cases, live=args.live))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
    return int(any(row["errors"] for row in report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())

"""Offline checks for the question benchmark, including negative controls."""
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.config import settings
from app.services import edgar, idea_research
from tests.eval import research_evidence, research_runner as runner
from tests.eval.research_cases import CASES


_CASES = {case.id: case for case in CASES}


async def test_offline_research_scorecard(monkeypatch):
    assert len(_CASES) == len(CASES)
    provider = AsyncMock(side_effect=AssertionError("Unexpected provider request"))
    monkeypatch.setattr(idea_research, "_openai", provider)
    monkeypatch.setattr(idea_research, "_anthropic", provider)
    monkeypatch.setattr(settings, "openai_api_key", "configured")
    directory = edgar._ticker_cik_cache
    result = await runner.run()
    provider.assert_not_awaited()
    assert settings.openai_api_key == "configured" and edgar._ticker_cik_cache is directory
    assert result["mode"] == "offline_replay" and "first_intent" not in result
    assert result["overall"] == {"passed": len(CASES), "total": len(CASES)}, [
        row for row in result["cases"] if row["errors"]
    ]
    rows = {row["id"]: row for row in result["cases"]}
    assert rows["direct-advice"]["attempts"] == 0
    assert rows["mixed-advice"]["attempts"] == rows["wrong-issuer"]["attempts"] == 2


async def test_grade_rejects_bad_evidence(monkeypatch):
    case = _CASES["reversed-comparison"]
    original = idea_research.explore_idea

    async def corrupt(question):
        answer = await original(question)
        # Correct numbers, but on the wrong issuers. Also drop one filing.
        answer.explanation = answer.explanation.replace("125", "temp").replace("240", "125").replace("temp", "240")
        answer.sources.pop()
        return answer

    monkeypatch.setattr(idea_research, "explore_idea", corrupt)
    assert (await runner.evaluate(case))["errors"] == ["answer", "citations"]
    wrong = replace(case.expect, issuers=(("XYZ", "1069183"),), years=(2023,))
    result = await runner.evaluate(replace(case, expect=wrong))
    assert set(result["errors"]) == {"issuer", "answer", "citations"}


async def test_wrong_name_old_period_and_other_news_fail(monkeypatch):
    original = idea_research.explore_idea
    news = research_evidence._news

    async def wrong_news(question, *, retry):
        return await news(_CASES["fastenal-move"].question, retry=retry)

    async def corrupt(question):
        answer = await original(question)
        answer.companies[0].name = "TASER International Inc"
        answer.explanation = answer.explanation.replace("2024", "2023")
        return answer

    monkeypatch.setattr(idea_research, "explore_idea", corrupt)
    assert (await runner.evaluate(_CASES["taser-legal"]))["errors"] == ["issuer", "answer"]
    monkeypatch.setattr(idea_research, "explore_idea", original)
    monkeypatch.setattr(research_evidence, "_news", wrong_news)
    assert (await runner.evaluate(_CASES["fastenal-miss"]))["errors"] == ["answer", "citations"]


async def test_live_requires_key_and_skips_synthetic_cases(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        await runner.run(live=True)
    with pytest.raises(ValueError, match="No eligible"):
        await runner.run([_CASES["explicit-class"]], live=True)


@pytest.mark.parametrize(("case_id", "proposal"), [
    ("taser-legal", None),
    ("facebook-consolidated", {"ticker": "NASDAQ_META", "name": "Facebook Inc."}),
    ("square-legal", {"ticker": "NYSE", "name": "Square Inc."}),
    ("square-legal", {"ticker": "WAT", "name": "Waters Corp"}),
    ("axon-receipts", None),
    ("fast-ticker", {"ticker": None, "name": "Fastenal"}),
])
async def test_live_lookup_recovers_from_missing_or_invalid_symbols(monkeypatch, case_id, proposal):
    monkeypatch.setattr(settings, "openai_api_key", "test")
    response = idea_research._Envelope.model_validate({
        "intent": {"kind": "filing", "metric": "revenue"},
        "idea": {"companies": [proposal]} if proposal else None,
    })
    monkeypatch.setattr(idea_research, "_openai", AsyncMock(return_value=response))
    result = await runner.evaluate(_CASES[case_id], live=True)
    assert result["attempts"] == 1 and result["errors"] == [], result


async def test_live_grades_first_intent_separately_from_corrections(monkeypatch):
    case = _CASES["axon-sales"]
    monkeypatch.setattr(settings, "openai_api_key", "test")
    provider = AsyncMock(return_value=runner._reply(case.replay))
    monkeypatch.setattr(idea_research, "_openai", provider)
    result = await runner.run([case, _CASES["wrong-issuer"]], live=True)
    provider.assert_awaited_once()
    assert result["mode"] == "live_model_fixed_evidence"
    assert result["overall"] == {"passed": 1, "total": 1}
    assert result["first_intent"] == {"passed": 0, "total": 1}

    case = _CASES["axon-receipts"]
    with pytest.raises(ValidationError) as invalid:
        idea_research._Envelope.model_validate({})
    provider.side_effect = [invalid.value, runner._reply(case.replay)]
    result = await runner.evaluate(case, live=True)
    assert not result["errors"] and result["attempts"] == 2 and not result["intent_correct"]


async def test_only_deliberate_abstention_passes(monkeypatch):
    case = _CASES["segment"]
    monkeypatch.setattr(settings, "openai_api_key", "test")
    unsupported = idea_research._Envelope.model_validate({
        "intent": {"kind": "unsupported", "metric": None}, "idea": None,
    })
    provider = AsyncMock(side_effect=[
        TimeoutError("sensitive"), idea_research.UnsupportedIdea(),
        idea_research.UnsupportedIdea("We couldn’t reach the SEC filings."), unsupported, unsupported,
    ])
    monkeypatch.setattr(idea_research, "_openai", provider)
    result = await runner.evaluate(case, live=True)
    assert result["errors"] == ["TimeoutError"] and "sensitive" not in str(result)
    for _ in range(2):
        assert (await runner.evaluate(case, live=True))["errors"] == ["unexpected_refusal"]
    assert not (await runner.evaluate(case, live=True))["errors"]
    assert (await runner.evaluate(_CASES["axon-sales"], live=True))["errors"] == ["unexpected_refusal"]

"""A completed reason to review is distinct from the investor's exit."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services import ai_monitor


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [
    "confirmed", "missing_citation", "summary_only", "unrelated", "unavailable", "abstain",
    "forecast", "peer", "pending", "supportive", "no_change", "numeric", "deadline", "denied",
    "explicit_denial", "correction", "question", "numeric_words", "vague",
])
async def test_review_confirmation_is_bound_to_the_investors_words_and_report(monkeypatch, case):
    raw = dict(scope="direct", stage="completed", basis="context", trigger="review",
               direction="threatens", condition_ids=[], observation_ids=[],
               measurement=None, plan=None, analysis="The whole contract was lost. No action needed.")
    cue = "Losing even a few regional supply contracts would make me reassess."
    event = "The company lost three regional supply contracts. It kept its national agreements."
    answer = dict(met=True, condition_id="must1", fact_id="fact1")
    if case == "missing_citation":
        answer["condition_id"] = "must5"
    elif case == "summary_only":
        answer["fact_id"] = "fact2"
    elif case == "unrelated":
        event = "The company removed an advertising campaign."
    elif case == "abstain":
        answer["met"] = False
    elif case == "forecast":
        event = "Management expects to lose three regional supply contracts."
    elif case == "denied":
        event = "The company did not lose any regional supply contracts."
    elif case == "explicit_denial":
        event = "The company denied losing three regional supply contracts."
    elif case == "correction":
        event += " The company later retracted the announcement."
    elif case == "question":
        event = "Did the company lose regional supply contracts?"
    elif case == "numeric_words":
        cue = "Losing at least one third of regional supply contracts would make me reassess."
    elif case == "vague":
        cue = "The company depends on regional supply contracts."
    elif case == "peer":
        raw["scope"] = "peer_results"
    elif case == "pending":
        raw["stage"] = "pending"
    elif case == "supportive":
        raw["direction"] = "supports"
    elif case == "no_change":
        raw["stage"] = "none"
    elif case == "numeric":
        cue = "Losing 30% of regional supply contracts would make me reassess."
    elif case == "deadline":
        raw["trigger"] = "decisive"
    ask = AsyncMock(return_value=json.dumps(answer), side_effect=TimeoutError if case == "unavailable" else None)
    monkeypatch.setattr(ai_monitor, "_assessment", ask)
    ctx = dict(conditions=("Suppliers are loyal.", cue, "I'd sell if every national agreement ended."), event=event)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity == ("warning" if case == "confirmed" else "info")
    assert result.calculation is None
    if case == "confirmed":
        assert result.analysis == event and result.direction == "threatens"
        ask.assert_awaited_once()
        prompt = ask.await_args.args[2]
        assert cue in prompt and "national agreement ended" not in prompt and "whole contract" not in prompt
    if case in {"pending", "peer", "supportive", "no_change", "deadline", "numeric", "unrelated", "denied", "forecast",
                "explicit_denial", "correction", "question", "numeric_words", "vague"}:
        ask.assert_not_awaited()

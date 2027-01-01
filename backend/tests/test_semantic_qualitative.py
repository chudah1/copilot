"""A second reading must independently locate the same completed qualitative exit."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services import ai_monitor
from app.services.qualitative_exit import exit_check


def example():
    data = dict(scope="direct", stage="completed", direction="threatens", basis="breach",
                trigger="decisive", condition_ids=["must1", "break2"], observation_ids=["fact2"],
                measurement=None, plan=None, analysis="Untrusted original verdict.")
    context = dict(
        conditions=("Accreditation opens new markets.", "The operator needs an operating licence.",
                    "A lower ranking would make me reassess. I exit if the operating licence is revoked."),
        event="The operator lost its top ranking. The regulator revoked its operating licence.",
        company_name="The operator", ticker="OP", ai_summary="Untrusted summary.",
    )
    reply = dict(met=True, condition_id="break2", exit_quote="I exit if the operating licence is revoked.",
                 fact_ids=["fact2"])
    return data, context, reply


def test_the_independent_reader_sees_all_source_text_but_not_the_prediction():
    raw, context, answer = example()
    check = exit_check(raw, context)
    prompt = json.loads(check.prompt)
    assert set(prompt) == {"issuer", "ticker", "conditions", "facts"}
    assert " ".join(prompt["conditions"].values()) == " ".join(context["conditions"])
    assert " ".join(prompt["facts"].values()) == context["event"]
    assert check.confirmed(json.dumps(answer))
    raw.update(condition_ids=["break1"], observation_ids=["fact1"], analysis="Different claim.")
    other = exit_check(raw, context)
    assert other.prompt == check.prompt
    assert not other.confirmed(json.dumps(answer))
    answer.update(condition_id="break1", exit_quote=prompt["conditions"]["break1"], fact_ids=["fact1"])
    assert not other.confirmed(json.dumps(answer))


@pytest.mark.parametrize("change", [
    {"met": False}, {"met": "yes"}, {"condition_id": "must1"}, {"condition_id": "break3"},
    {"fact_ids": []}, {"fact_ids": ["fact1"]}, {"fact_ids": ["fact2", "fact2"]},
    {"fact_ids": ["fact2", "fact3"]}, {"exit_quote": "I exit"}, {"override": True},
])
def test_unverified_or_changed_citations_do_not_confirm_an_exit(change):
    raw, context, answer = example()
    assert not exit_check(raw, context).confirmed(json.dumps(answer | change))


def test_a_single_sentence_can_contain_both_a_review_and_an_exit():
    raw, context, answer = example()
    cue = "I would review a lower ranking"
    context["conditions"] = (*context["conditions"][:2], f"{cue}, but {answer['exit_quote']}")
    raw["condition_ids"] = ["break1"]
    answer["condition_id"] = "break1"
    check = exit_check(raw, context)
    assert check.confirmed(json.dumps(answer))
    assert not check.confirmed(json.dumps(answer | {"exit_quote": cue}))


def test_all_cited_facts_must_be_independently_confirmed():
    raw, context, answer = example()
    check = exit_check(raw, context)
    assert check.confirmed(json.dumps(answer | {"fact_ids": ["fact2", "fact1"]}))
    assert not check.confirmed(json.dumps(answer | {"fact_ids": ["fact2", "fact404"]}))
    raw["observation_ids"] = ["fact1", "fact2"]
    check = exit_check(raw, context)
    assert not check.confirmed(json.dumps(answer))
    assert check.confirmed(json.dumps(answer | {"fact_ids": ["fact2", "fact1"]}))


@pytest.mark.parametrize("change", [
    {"measurement": {}}, {"plan": {}}, {"scope": "peer_results"}, {"stage": "pending"},
    {"basis": "context"}, {"direction": "supports"},
])
def test_only_direct_completed_qualitative_claims_need_confirmation(change):
    raw, context, _ = example()
    assert exit_check(raw | change, context) is None


def test_simple_exits_and_already_verified_numerical_conditions_are_out_of_scope():
    raw, context, _ = example()
    context["conditions"] = (*context["conditions"][:2], "I exit if the operating licence is revoked.")
    assert exit_check(raw | {"condition_ids": ["break1"]}, context) is None
    context["conditions"] = (*context["conditions"][:2], "Lost licences concern me. I sell below 20% margin.")
    assert exit_check(raw, context) is None


def test_even_a_verbatim_different_exit_is_not_a_confirmation():
    raw, context, answer = example()
    other_exit = "I sell on the permanent closure of the network."
    context["conditions"] = (*context["conditions"][:2], f"{other_exit} {answer['exit_quote']}")
    assert not exit_check(raw, context).confirmed(json.dumps(
        answer | {"condition_id": "break1", "exit_quote": other_exit}
    ))


def test_two_readers_agreeing_on_the_wrong_consequence_is_not_an_exit():
    raw, context, answer = example()
    cue = "An inspection would send me back to the regulator's records."
    context["conditions"] = (*context["conditions"][:2], f"{cue} {answer['exit_quote']}")
    raw.update(condition_ids=["break1"], observation_ids=["fact1"])
    context["event"] = "The operator had an inspection. Its licence remains valid."
    answer.update(condition_id="break1", exit_quote=cue, fact_ids=["fact1"])
    assert not exit_check(raw, context).confirmed(json.dumps(answer))


@pytest.mark.parametrize("fault", ["invalid", "missing", "oversized"])
def test_an_unverifiable_claim_is_not_treated_as_exempt(fault):
    raw, context, answer = example()
    if fault == "invalid":
        raw["observation_ids"] = ["fact404"]
    elif fault == "missing":
        raw["condition_ids"] = ["must1"]
    else:
        context["event"] = "x" * 12001
    check = exit_check(raw, context)
    assert not check.prompt and not check.confirmed(json.dumps(answer))


@pytest.mark.parametrize("mode", ["agree", "disagree", "review", "unavailable", "malformed"])
async def test_exit_verification_is_wired_into_classification(monkeypatch, mode):
    raw, context, answer = example()
    if mode == "review":
        raw.update(condition_ids=["break1"], observation_ids=["fact1"])
        answer.update(condition_id="break1", fact_ids=["fact1"],
                      exit_quote="A lower ranking would make me reassess.")
    if mode == "disagree":
        answer["met"] = False
    call = AsyncMock(return_value="{" if mode == "malformed" else json.dumps(answer),
                     side_effect=TimeoutError if mode == "unavailable" else None)
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    context.pop("ai_summary")
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), context)
    call.assert_awaited_once()
    assert call.await_args.kwargs == {"exit_review": True}
    assert result.severity == ("thesis_breaking" if mode == "agree" else "warning")
    if mode != "agree":
        assert raw["analysis"] not in result.analysis

"""Exercise the decision point, not the reader's choice of a calculation plan."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services import ai_monitor
from tests.test_calculation_pipeline import margin
from tests.test_semantic_calculation import example, spec


@pytest.mark.parametrize("fault", ["bad_reference", "no_plan", "unused_step", "wrong_shape"])
async def test_rebuild_from_sources_not_the_classifiers_wiring(monkeypatch, fault):
    data, ctx = example()
    data["plan"] = {
        "bad_reference": {"steps": [{"operation": "divide", "inputs": ["r1", "99"]}], "outputs": ["s1"]},
        "no_plan": None,
        "unused_step": data["plan"],
        "wrong_shape": {"steps": [], "outputs": ["r1"]},
    }[fault]
    reader = AsyncMock(return_value=json.dumps(spec()))
    monkeypatch.setattr(ai_monitor, "_assessment", reader)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(data), ctx)
    assert result.severity == "thesis_breaking"
    assert result.calculation["results"] == ["85"]
    assert reader.await_count == 2
    assert reader.await_args_list[0].args == reader.await_args_list[1].args
    assert all("125%" not in call.args[2] and "99" not in call.args[2] for call in reader.await_args_list)


@pytest.mark.parametrize("fault", ["conflict", "nonbreach", "timeout", "unknown_id", "review"])
async def test_no_second_chance_after_a_negative_or_unproven_test(monkeypatch, fault):
    data, ctx = example()
    data["plan"] = None
    audit = spec()
    if fault == "conflict":
        audit["tests"][0]["expression"] = "divide(subtract(f1,f3,f4),f2)"
    if fault == "nonbreach":
        ctx["event"] = ctx["event"].replace("$240", "$250")
        data["measurement"]["readings"][0]["quantity"] = "$250"
    if fault == "unknown_id":
        data["observation_ids"] = ["fact99"]
    if fault == "review":
        data["trigger"] = "review"
    reader = AsyncMock(side_effect=[json.dumps(spec()), TimeoutError() if fault == "timeout" else json.dumps(audit)])
    monkeypatch.setattr(ai_monitor, "_assessment", reader)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(data), ctx)
    assert result.severity != "thesis_breaking" and not result.calculation
    assert "125%" not in result.analysis
    assert reader.await_count == {"unknown_id": 0, "review": 0, "nonbreach": 1}.get(fault, 2)


@pytest.mark.parametrize("fault", ["mixed_year", "wrong_year", "mixed_quarter", "movement", "additional", "qualified"])
@pytest.mark.parametrize("proposed", [True, False])
async def test_two_matching_formulas_cannot_override_the_written_test(monkeypatch, proposed, fault):
    raw, ctx = margin()
    why, definition, stop = ctx["conditions"]
    if fault == "mixed_year":
        ctx["event"] = ctx["event"].replace("$310 in 2026", "$310 in 2025")
    elif fault == "wrong_year":
        definition = definition.replace("annual", "2027 annual")
    elif fault == "mixed_quarter":
        ctx["event"] = ctx["event"].replace("in 2026", "in Q1 2026").replace("$310 in Q1", "$310 in Q2")
    elif fault == "movement":
        stop = stop.replace("falls below 30%", "falls by more than 20%")
        raw["measurement"].update(threshold="20%", operator=">")
    elif fault == "additional":
        stop = stop.rstrip(".") + " and the CEO resigns."
    else:
        stop += " This only counts if management resigns."
    ctx["conditions"] = (why, definition, stop)
    raw["plan"] = None
    if not proposed:
        raw.update(basis="context", measurement=None, observation_ids=[], condition_ids=[])

    expression = "divide(subtract(f1,f3,f5),f1)"
    reply = (dict(intent="exit", scope_matches=True, tests=[dict(period="single", expression=expression)])
             if proposed else dict(expression=expression, prior=[], excluded=[]))
    reader = AsyncMock(return_value=json.dumps(reply))
    monkeypatch.setattr(ai_monitor, "_assessment", reader)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity != "thesis_breaking" and not result.calculation


@pytest.mark.parametrize("scope,stage", [("direct", "pending"), ("competitive_move", "completed")])
async def test_unsupported_review_claim_is_removed_even_when_no_reader_runs(monkeypatch, scope, stage):
    raw, ctx = example()
    ctx["event"] = "The report lists 6% lower volume."
    raw.update(scope=scope, stage=stage, basis="pressure", trigger="review", condition_ids=[],
               observation_ids=[], measurement=None, plan=None, analysis="Volume fell by 55%.")
    reader = AsyncMock()
    monkeypatch.setattr(ai_monitor, "_assessment", reader)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert (result.severity, result.direction, result.analysis) == ("info", "neutral", ctx["event"])
    reader.assert_not_awaited()


async def test_unconfirmed_exit_cannot_publish_a_calculated_breach_without_a_date(monkeypatch):
    raw, ctx = margin()
    raw.update(basis="pressure", stage="incomplete", trigger="decisive", measurement=None,
               plan=None, condition_ids=[], observation_ids=[], analysis="At 12% the margin is below your limit.")
    ctx["event"] = "The report lists $88 of expenses against $100 of revenue, with no dates."
    reader = AsyncMock()
    monkeypatch.setattr(ai_monitor, "_assessment", reader)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert (result.severity, result.analysis, result.calculation) == ("warning", ctx["event"], None)
    reader.assert_not_awaited()


async def test_two_monthly_ratios_keep_their_columns_and_units(monkeypatch):
    raw, ctx = example()
    ctx["conditions"] = ("The fleet must stay busy.", "I track completed jobs per van.",
                         "I sell below 5 jobs per van in each of two consecutive months.")
    ctx["event"] = "June / July respectively: completed jobs 45 / 48; vans 10 / 12."
    raw.update(condition_ids=["must1", "break1"], observation_ids=["fact1"], plan=None)
    raw["measurement"].update(
        metric="jobs per van", threshold="5 jobs per van", cadence="month", count=2,
        readings=[dict(fact_id="fact1", quantity=q, period=p, metric=m, status="actual")
                  for m, p, q in [("jobs", "June", "45"), ("jobs", "July", "48"),
                                  ("vans", "June", "10"), ("vans", "July", "12")]])
    reply = dict(intent="exit", scope_matches=True, tests=[
        dict(period="June", expression="divide(f1,f3)"), dict(period="July", expression="divide(f2,f4)")])
    monkeypatch.setattr(ai_monitor, "_assessment", AsyncMock(return_value=json.dumps(reply)))
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.calculation["results"] == ["4.5", "4"]
    assert result.calculation["unit_label"] == "jobs per van"
    assert [r["period"] for r in result.calculation["inputs"]] == ["June", "July", "June", "July"]

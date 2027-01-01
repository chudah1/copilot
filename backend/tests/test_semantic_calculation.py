"""The reader assigns roles, never numbers, to original source occurrences."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services import ai_monitor
from app.services.calculation_contract import compile_expression
from app.services.semantic_calculation import prepare_semantic


def example():
    context = dict(conditions=("Service revenue funds replacement equipment.",
                               "Compare cash receipts less refunds with the cost of equipment this quarter.",
                               "I'd be out below 90% coverage. Exclude loans from receipts."),
                   event="This quarter receipts were $240 including $40 borrowed. Refunds were $30. Equipment cost $200.")
    data = dict(scope="direct", stage="completed", basis="breach", trigger="decisive", direction="threatens",
                condition_ids=["must1", "break1", "break2"], observation_ids=["fact1", "fact2", "fact3"],
                analysis="The reported ratio was 125%.",
                measurement=dict(condition_id="break1", metric="coverage", threshold="90%", operator="<",
                                 kind="level", cadence="quarter", count=1, calculation="ratio",
                                 readings=[dict(fact_id=f"fact{n}", metric=m, quantity=q, period="", status="actual")
                                           for n, m, q in [(1, "receipts", "$240"), (1, "borrowed", "$40"),
                                                           (2, "refunds", "$30"), (3, "Equipment", "$200")]]),
                plan=dict(steps=[dict(operation="divide", inputs=["r1", "r4"])], outputs=["s1"]))
    return data, context


def spec():
    return dict(intent="exit", limit="c1", unit="%", operator="<", kind="level", period="quarter",
                population="equipment", definition=["must1", "break1", "break2"],
                operands=[dict(ref=f"f{i}", role=name, basis="current", unit="$")
                          for i, name in enumerate(["receipts", "loans", "refunds", "cost"], 1)],
                excluded=[], expression="divide(subtract(subtract(f1,f2),f3),f4)")


def test_extracts_from_original_text_not_the_previous_summary():
    data, ctx = example()
    request = prepare_semantic(data, ctx)
    assert request and "125%" not in request.prompt and "r4" not in request.prompt
    assert "Exclude loans" in request.prompt and "f4" in request.prompt
    bound = request.extract(json.dumps(spec()))
    assert bound.limit.quote == "90%" and bound.limit.value == 90
    assert [q.quote for q in bound.inputs] == ["$240", "$40", "$30", "$200"]


@pytest.mark.parametrize("fault", ["forecast", "invented", "peer", "partial", "trigger", "blank", "threshold"])
def test_unsafe_inputs_do_not_reach_extraction(fault):
    data, ctx = example()
    if fault == "forecast":
        ctx["event"] = ctx["event"].replace("cost $200", "is projected to cost $200")
    if fault == "invented":
        data["measurement"]["readings"][2]["quantity"] = "$300"
    if fault == "peer":
        data["scope"] = "peer_results"
    if fault == "partial":
        data["observation_ids"].pop()
    if fault == "trigger":
        data["trigger"] = "review"
    if fault == "blank":
        ctx["conditions"] = (*ctx["conditions"][:2], "")
    if fault == "threshold":
        data["measurement"]["threshold"] = "9%"
    assert prepare_semantic(data, ctx) is None


@pytest.mark.parametrize("fault", ["made_up", "review", "magnitude", "omit", "repeat", "not_exit", "missing_scope"])
def test_extraction_cannot_invent_or_replace_source_ids(fault):
    request = prepare_semantic(*example())
    read = spec()
    if fault == "made_up":
        read["operands"][0]["ref"] = "f99"
    if fault == "review":
        read["intent"] = "review"
    if fault == "magnitude":
        read["operands"][0]["value"] = 1000
    if fault == "omit":
        read["excluded"] = ["f2"]
        read["operands"].pop(1)
    if fault == "repeat":
        read["operands"].append(read["operands"][0])
    if fault == "not_exit":
        read["limit"] = "f1"
    if fault == "missing_scope":
        read["definition"].remove("break1")
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


def test_compute_from_source_not_claimed_result():
    request = prepare_semantic(*example())
    proof = request.calculate(request.extract(json.dumps(spec())))
    assert proof.result.value == 85 and proof.result.unit == "%"


@pytest.mark.parametrize("fault", ["literal", "wrong_unit", "wrong_op", "unused", "raw_id", "prior"])
def test_reject_unsafe_arithmetic(fault):
    request = prepare_semantic(*example())
    read = spec()
    if fault == "literal":
        read["expression"] = "divide(subtract(f1,70),f4)"
    if fault == "wrong_unit":
        read["operands"][1]["unit"] = "day"
    if fault == "wrong_op":
        read["operator"] = ">"
    if fault == "unused":
        read["expression"] = "divide(f1,f4)"
    if fault == "raw_id":
        read["expression"] = read["expression"].replace("f1", "r1")
    if fault == "prior":
        read["operands"][1]["basis"] = "prior"
    with pytest.raises(ValueError):
        request.calculate(request.extract(json.dumps(read)))


@pytest.mark.parametrize("cost", ["$180", "$170"])
def test_exact_boundary_and_nonbreach_are_not_promoted(cost):
    raw, ctx = example()
    ctx["event"] = ctx["event"].replace("$240", "$232")
    raw["measurement"]["readings"][0]["quantity"] = "$232"
    ctx["event"] = ctx["event"].replace("$200", cost)
    raw["measurement"]["readings"][-1]["quantity"] = cost
    request = prepare_semantic(raw, ctx)
    assert request.calculate(request.extract(json.dumps(spec()))) is None


def test_long_products_use_only_binary_steps():
    plan = compile_expression("multiply(f1,f2,f3,c1)", "number")
    assert [s.inputs for s in plan.steps] == [["f1", "f2"], ["s1", "f3"], ["s2", "c1"]]


def test_incomplete_role_list_cannot_supply_a_number_or_override_a_source():
    raw, ctx = example()
    read = spec()
    read["operands"].pop()
    with pytest.raises(ValueError):
        prepare_semantic(raw, ctx).extract(json.dumps(read))
    ctx["event"] = ctx["event"].replace("$", "")
    for row in raw["measurement"]["readings"]:
        row["quantity"] = row["quantity"].lstrip("$")
    for row in read["operands"]:
        row["unit"] = "number"
    request = prepare_semantic(raw, ctx)
    assert request.calculate(request.extract(json.dumps(read))).result.value == 85
    read["expression"] = "subtract(subtract(f1,f2),f3)"
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


def test_period_identity_uses_distinct_dates_not_number_of_mentions():
    from app.services.semantic_calculation import _same_period
    assert _same_period("April quarter", "April quarter (ended April 30)")
    assert not _same_period("April 2024", "April 2025")
    assert not _same_period("Q3 fiscal 2024", "Q4 fiscal 2024")


def test_literal_recovery_requires_unique_cited_written_factor():
    raw, ctx = example()
    why, definition, stop = ctx["conditions"]
    period = "Use a fixed 28-day period."
    ctx["conditions"] = (why, definition + " " + period, stop)
    assert prepare_semantic(raw, ctx, literal_refs=("28",)) is None
    raw["condition_ids"].append("must2")
    request = prepare_semantic(raw, ctx, literal_refs=("28",))
    assert request and "c1" in request.required
    assert prepare_semantic(raw, ctx, literal_refs=("29",)) is None
    assert prepare_semantic(raw, ctx, literal_refs=("r8",)) is None
    ctx["conditions"] = (why, definition + " " + period + " " + period, stop)
    raw["condition_ids"].append("must3")
    assert prepare_semantic(raw, ctx, literal_refs=("28",)) is None


def test_different_periods_do_not_mix_even_when_both_are_actuals():
    raw, ctx = example()
    ctx["event"] = ctx["event"].replace("Refunds were", "Last year refunds were")
    assert prepare_semantic(raw, ctx) is None


def test_cardinal_citation_still_needs_a_unique_source_count():
    raw, ctx = example()
    ctx["event"] = ctx["event"].replace("$30", "thirty")
    raw["measurement"]["readings"][2]["quantity"] = "30"
    assert prepare_semantic(raw, ctx) is not None
    ctx["event"] = ctx["event"].replace("thirty", "thirty out of thirty")
    assert prepare_semantic(raw, ctx) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("claim,expected", [
    ("Volume fell by 15%.", "info"), ("A 5% decline.", "info"),
    ("Volume fell by 6%.", "warning"), ("Volume fell to 15%.", "warning"),
])
async def test_uncited_relative_loss_cannot_trigger_a_warning(claim, expected):
    raw, ctx = example()
    ctx["event"] = "The report lists 6% lower volume."
    raw.update(basis="pressure", trigger="review", condition_ids=[], observation_ids=[],
               measurement=None, plan=None, analysis=claim)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity == expected
    if expected == "info":
        assert result.analysis == ctx["event"] and result.direction == "neutral"


def test_multiple_deductions_must_keep_the_left_operand():
    plan = compile_expression("subtract(f1,f2,f3)", "$")
    assert [s.inputs for s in plan.steps] == [["f1", "f2"], ["s1", "f3"]]


def test_source_rate_can_complete_bare_money_but_never_override_a_conflicting_rate():
    raw, ctx = example()
    ctx["conditions"] = (ctx["conditions"][0], "Compare annual fees after insurance to previous annual fees.",
                         "I sell below 90% on this basis.")
    ctx["event"] = "Fees were $240 a year. Insurance was $40 annually. Earlier annual fees were $250."
    raw["condition_ids"].remove("break2")
    raw["measurement"]["readings"] = [
        dict(fact_id=f"fact{i}", quantity=q, metric=m, period="", status="actual")
        for i, (q, m) in enumerate([("$240", "fees"), ("$40", "insurance"), ("$250", "fees")], 1)]
    req = prepare_semantic(raw, ctx)
    read = spec()
    read.update(definition=["break1", "must1"], period="year", population="fees",
                expression="divide(subtract(f1,f2),f3)", operands=read["operands"][:3])
    proof = req.calculate(req.extract(json.dumps(read)))
    assert proof.result.value == 80 and all(q.unit == "$/year" for q in proof.readings)
    read["operands"][0]["unit"] = "$/month"
    with pytest.raises(ValueError):
        req.calculate(req.extract(json.dumps(read)))


@pytest.mark.parametrize("stop", ["I would not sell below 90%.", "I would hold below 90%.",
                                  "I might exit below 90%.", "I review below 90%."])
def test_no_decisive_exit(stop):
    raw, ctx = example()
    ctx["conditions"] = (*ctx["conditions"][:2], stop)
    raw["condition_ids"].remove("break2")
    assert prepare_semantic(raw, ctx) is None


def test_reader_cannot_add_an_uncited_forecast_as_an_operand():
    raw, ctx = example()
    ctx["event"] += " Another $60 in reserves is projected."
    request = prepare_semantic(raw, ctx)
    read = spec()
    read["operands"].append(dict(ref="f5", role="reserves", basis="current", unit="$"))
    read["expression"] = read["expression"].replace("f1", "subtract(f1,f5)")
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


@pytest.mark.asyncio
async def test_grounded_contradiction_is_final(monkeypatch):
    raw, ctx = example()
    from app.services.condition_verification import Verification
    monkeypatch.setattr(ai_monitor, "extract_measurement", lambda *a, **kw: object())
    monkeypatch.setattr(ai_monitor, "verify_condition", lambda **kw: Verification("contradicted", False))
    call = AsyncMock(return_value=json.dumps(spec()))
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    raw["plan"] = None
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity == "warning" and not result.calculation
    call.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["verified", "disagreement", "timeout", "bad_json", "scope", "period", "intent"])
async def test_independent_audit_never_sees_an_answer(monkeypatch, mode):
    raw, ctx = example()
    raw["plan"] = None
    audit = spec()
    audit["expression"] = "divide(subtract(f1,add(f3,f2)),f4)"
    audit["operands"].reverse()
    if mode == "disagreement":
        audit["expression"] = "divide(subtract(subtract(f4,f2),f3),f1)"
    if mode == "scope":
        audit["population"] = "entire group"
    if mode == "period":
        audit["period"] = "year"
    if mode == "intent":
        audit["intent"] = "review"
    second = {"timeout": TimeoutError(), "bad_json": "{"}.get(mode, json.dumps(audit))
    calls = AsyncMock(side_effect=[json.dumps(spec()), second])
    monkeypatch.setattr(ai_monitor, "_assessment", calls)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert [c.kwargs for c in calls.await_args_list] == [{"semantic": "extract"}, {"semantic": "audit"}]
    for c in calls.await_args_list:
        assert not any(t in c.args[2] for t in ("125%", "85%", "divide("))
    if mode == "verified":
        assert result.severity == "thesis_breaking" and result.calculation["results"] == ["85"]
        assert "85%" in result.analysis and "125%" not in result.analysis
    else:
        assert result.severity == "warning" and result.calculation is None and result.analysis == ctx["event"]

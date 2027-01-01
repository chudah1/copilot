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
    return dict(intent="exit", scope_matches=True,
                tests=[dict(period="single", expression="divide(subtract(subtract(f1,f2),f3),f4)")])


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
        read["tests"][0]["expression"] = "divide(subtract(f99,f2,f3),f4)"
    if fault == "review":
        read["intent"] = "review"
    if fault == "magnitude":
        read["tests"][0]["value"] = 1000
    if fault == "omit":
        read["tests"][0]["expression"] = "divide(subtract(f1,f3),f4)"
    if fault == "repeat":
        read["tests"] *= 2
    if fault == "not_exit":
        read["tests"][0]["expression"] = "divide(subtract(f1,f2,f3),c1)"
    if fault == "missing_scope":
        read["scope_matches"] = False
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


def test_compute_from_source_not_claimed_result():
    request = prepare_semantic(*example())
    proof = request.calculate(request.extract(json.dumps(spec())))
    assert proof.outputs[0].result.value == 85 and proof.outputs[0].result.unit == "%"


@pytest.mark.parametrize("fault", ["literal", "wrong_unit", "wrong_op", "unused", "raw_id", "prior"])
def test_reject_unsafe_arithmetic(fault):
    request = prepare_semantic(*example())
    read = spec()
    if fault == "literal":
        read["tests"][0]["expression"] = "divide(subtract(f1,70),f4)"
    if fault == "wrong_unit":
        read["unit"] = "day"
    if fault == "wrong_op":
        read["operator"] = ">"
    if fault == "unused":
        read["tests"][0]["expression"] = "divide(f1,f4)"
    if fault == "raw_id":
        read["tests"][0]["expression"] = read["tests"][0]["expression"].replace("f1", "r1")
    if fault == "prior":
        read["kind"] = "decrease"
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


def test_operand_roles_are_not_required_or_permitted():
    raw, ctx = example()
    read = spec()
    with pytest.raises(ValueError):
        prepare_semantic(raw, ctx).extract(json.dumps(dict(read, operands=[])))
    ctx["event"] = ctx["event"].replace("$", "")
    for row in raw["measurement"]["readings"]:
        row["quantity"] = row["quantity"].lstrip("$")
    request = prepare_semantic(raw, ctx)
    assert request.calculate(request.extract(json.dumps(read))).outputs[0].result.value == 85
    read["tests"][0]["expression"] = "subtract(subtract(f1,f2),f3)"
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


def test_single_observation_cannot_supply_its_own_period():
    request = prepare_semantic(*example())
    read = spec()
    read["tests"][0]["period"] = "Q4 fiscal 2024"
    with pytest.raises(ValueError):
        request.extract(json.dumps(read))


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
    read.update(tests=[dict(period="single", expression="divide(subtract(f1,f2),f3)")])
    proof = req.calculate(req.extract(json.dumps(read)))
    assert proof.outputs[0].result.value == 80 and all(q.unit == "$/year" for q in proof.outputs[0].readings)
    read["unit"] = "$/month"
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
    read["tests"][0]["expression"] = read["tests"][0]["expression"].replace("f1", "subtract(f1,f5)")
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
    audit["tests"][0]["expression"] = "divide(subtract(f1,add(f3,f2)),f4)"
    if mode == "disagreement":
        audit["tests"][0]["expression"] = "divide(subtract(subtract(f4,f2),f3),f1)"
    if mode == "scope":
        audit["scope_matches"] = False
    if mode == "period":
        audit["tests"][0]["period"] = "year"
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

def test_distinct_source_and_action_sentences_and_direct_label():
    raw, ctx = example()
    ctx["conditions"] = (*ctx["conditions"][:2], "My minimum is 90% coverage. Below that I sell.")
    raw["measurement"].update(calculation="direct", operator=">=")
    request = prepare_semantic(raw, ctx)
    assert request is not None
    read = json.dumps(spec())
    receipt = request.confirm(request.calculate(request.extract(read)), read)
    assert receipt["results"] == ["85"] and receipt["condition"] == ctx["conditions"][2]


def test_unrelated_or_negated_exit_cannot_bind_to_an_earlier_limit():
    raw, ctx = example()
    for action in ("Below that I would not sell.", "I sell if leverage rises.", "Below that I might sell."):
        ctx["conditions"] = (*ctx["conditions"][:2], "My minimum is 90% coverage. " + action)
        assert prepare_semantic(raw, ctx) is None


def test_comparing_two_net_amounts_with_the_same_starting_amount():
    raw, ctx = example()
    ctx["conditions"] = ("Fees should cover costs.", "Compare the two net amounts.",
                         "I sell if net earnings erosion exceeds $10.")
    raw.update(condition_ids=["must1", "break1"])
    raw["measurement"].update(threshold="$10", operator=">")
    req = prepare_semantic(raw, ctx)
    read = spec()
    read["tests"][0]["expression"] = "subtract(subtract(f1,f2),subtract(add(f1,f3),f4))"
    payload = json.dumps(read)
    proof = req.calculate(req.extract(payload))
    receipt = req.confirm(proof, payload)
    assert receipt["results"] == ["130"]
    assert {q["quantity"] for q in receipt["inputs"]} == {"$40", "$30", "$200"}
    for invalid in ("subtract(add(f1,f2,f3,f4),f1)", "subtract(subtract(f1,f2),subtract(f3,f1,f4))"):
        read["tests"][0]["expression"] = invalid
        with pytest.raises(ValueError):
            req.calculate(req.extract(json.dumps(read)))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["verified", "exit", "conflicting", "reversed", "false_scope", "timeout"])
async def test_review_requires_independent_change_proof_and_cannot_authorize_exit(mode, monkeypatch):
    raw, ctx = example()
    ctx["conditions"] = ("Revenue growth.", "Compare like-for-like sales only.",
                         "A decline of 8% or more triggers review. I exit on two in a row.")
    ctx["event"] = "Current sales were $100 including $10 from new shops. Prior matched sales were $100."
    raw.update(basis="pressure", trigger="review", measurement=None, plan=None, condition_ids=[],
               observation_ids=[], analysis="Sales fell by 55%.")
    read = dict(intent="review", scope_matches=True,
                tests=[dict(period="single", expression="decrease(subtract(f1,f2),f3)")])
    first = json.dumps(read)
    if mode == "exit":
        read["intent"] = "exit"
    if mode == "conflicting":
        read["tests"][0]["expression"] = "decrease(subtract(f3,f2),f1)"
    if mode == "reversed":
        read["tests"][0]["expression"] = "increase(subtract(f1,f2),f3)"
    if mode == "false_scope":
        read["scope_matches"] = False
    call = AsyncMock(side_effect=[first, TimeoutError() if mode == "timeout" else json.dumps(read)])
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert not result.calculation and "55%" not in result.analysis
    assert result.severity == ("warning" if mode == "verified" else "info")
    if mode == "verified":
        assert "10%" in result.analysis


@pytest.mark.parametrize("mode", ["verified", "crossed", "repeat", "reversed", "one_safe"])
def test_each_report_column_must_independently_breach(mode):
    raw, ctx = example()
    ctx["conditions"] = ("Sales cover costs.", "Compare sales with costs in each half.",
                         "I sell after two successive halves below 90% coverage.")
    ctx["event"] = ("For the first and second halves sales were $70 and $60. "
                    "Costs were $100 and $80.")
    raw.update(condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2"])
    raw["measurement"].update(count=2, readings=[
        dict(fact_id="fact1" if i < 2 else "fact2", metric="sales" if i < 2 else "costs",
             quantity=q, status="actual", period="") for i, q in enumerate(("$70", "$60", "$100", "$80"))])
    expressions = ["divide(f1,f3)", "divide(f2,f4)"]
    if mode == "crossed":
        expressions = ["divide(f1,f4)", "divide(f2,f3)"]
    if mode == "repeat":
        expressions[1] = expressions[0]
    if mode == "reversed":
        expressions.reverse()
    if mode == "one_safe":
        ctx["event"] = ctx["event"].replace("$60", "$72")
        raw["measurement"]["readings"][1]["quantity"] = "$72"
    request = prepare_semantic(raw, ctx)
    assert request
    payload = json.dumps(dict(spec(), tests=[dict(period=p, expression=e)
                                             for p, e in zip(request.periods, expressions, strict=True)]))
    if mode in {"repeat", "crossed", "reversed"}:
        with pytest.raises(ValueError):
            request.calculate(request.extract(payload))
        return
    proof = request.calculate(request.extract(payload))
    if mode == "one_safe":
        assert proof is None
    else:
        receipt = request.confirm(proof, payload)
        assert receipt["results"] == ["70", "75"]
        assert [s["inputs"] for s in receipt["plan"]["steps"]] == [["r1", "r3"], ["r2", "r4"]]


def test_underlying_forecast_requires_a_matching_explicit_snapshot():
    raw, ctx = example()
    ctx["conditions"] = (ctx["conditions"][0], "At the April update I mark next year's forward coverage.",
                         "I sell below 90% at the April check.")
    raw["condition_ids"].remove("break2")
    ctx["event"] = ctx["event"].replace("Equipment cost", "The April report forecasts equipment cost")
    raw["measurement"]["readings"][-1]["status"] = "forecast"
    assert prepare_semantic(raw, ctx)
    for condition in ("I sell on actual coverage below 90%.", "I sell below 90% at the June check."):
        ctx["conditions"] = (*ctx["conditions"][:2], condition)
        assert prepare_semantic(raw, ctx) is None


@pytest.mark.parametrize("mode", ["complete", "missing_counts", "swapped", "no_multiplier"])
def test_reported_group_counts_can_be_in_the_metric_not_the_quantity(mode):
    raw, ctx = example()
    ctx["conditions"] = ("Unit volume.", "Total revenue across all stalls.", "I sell below $500.")
    ctx["event"] = "Four small stalls each earned $30 and two large stalls each earned $80."
    raw.update(condition_ids=["must1", "break1"], observation_ids=["fact1"])
    raw["measurement"].update(threshold="$500", readings=[
        dict(fact_id="fact1", quantity=q, metric=m, period="", status="actual")
        for q, m in [("$30", "Four small stalls each earned"), ("$80", "two large stalls each earned")]])
    request = prepare_semantic(raw, ctx)
    read = spec()
    read["tests"][0]["expression"] = dict(
        complete="add(multiply(f1,f2),multiply(f3,f4))",
        missing_counts="add(f2,f4)", swapped="add(multiply(f1,f4),multiply(f3,f2))",
        no_multiplier="add(f1,f2,f3,f4)",
    )[mode]
    payload = json.dumps(read)
    if mode == "complete":
        assert request.confirm(request.calculate(request.extract(payload)), payload)["results"] == ["280"]
    else:
        with pytest.raises(ValueError):
            request.extract(payload)


def test_quoted_snapshot_inputs_do_not_depend_on_status_labels():
    raw, ctx = example()
    ctx["conditions"] = ("Coverage.", "At the April update I value the forward coverage.",
                         "I sell below 90% at the April check.")
    raw["condition_ids"].remove("break2")
    ctx["event"] = "April quoted fees were $240 including $40 borrowed. Refunds were $30. Equipment cost $200."
    raw["measurement"]["readings"][0]["status"] = "other"
    raw["measurement"]["readings"][-1]["status"] = "forecast"
    assert prepare_semantic(raw, ctx)
    ctx["event"] = ctx["event"].replace("quoted", "hypothetical")
    assert prepare_semantic(raw, ctx) is None

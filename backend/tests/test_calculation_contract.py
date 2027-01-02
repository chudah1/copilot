"""Classification must recover omitted arithmetic without trusting a model's numerical claims."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services import ai_monitor


def example():
    context = dict(
        conditions=("Customers keep their equipment.",
                    "My annual return share is returned machines across all branches divided by machines sold.",
                    "I sell if the annual return share is above one third."),
        event=("The annual report showed 90 machines sold at the main branch with 45 returned. "
               "Other branches sold 60 and had 10 returned. Repairs totalled 10."),
    )
    raw = dict(basis="context", trigger="decisive", direction="supports", stage="completed",
               scope="direct", condition_ids=[], observation_ids=[], measurement=None,
               plan=None, analysis="Returns were safely below the limit at 8%.")
    return raw, context


def op(operation, *args):
    return f"{operation}({','.join(map(str, args))})"


def read(expression, excluded=("f5",), prior=()):
    return dict(expression=expression, excluded=list(excluded), prior=list(prior))


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", [None, "safe", "equal", "repeated_value", "unaccounted", "threshold",
                                   "arbitrary", "fake_id", "timeout", "abstain", "prior", "wrong_sign"])
async def test_two_blind_reads_bind_the_same_sources_before_comparison(monkeypatch, fault):
    raw, context = example()
    first = read(op("divide", op("add", "f2", "f4"), op("add", "f1", "f3")))
    second = read(op("divide", op("add", "f4", "f2"), op("add", "f3", "f1")))
    if fault in {"safe", "equal"}:
        context["event"] = context["event"].replace("45 returned", "40 returned" if fault == "equal" else "39 returned")
    elif fault == "repeated_value":
        second = read(op("divide", op("add", "f5", "f2"), op("add", "f1", "f3")), excluded=["f4"])
    elif fault == "unaccounted":
        first["excluded"] = []
    elif fault in {"threshold", "arbitrary", "fake_id"}:
        first["expression"] = first["expression"].replace("f4", {"threshold": "c1", "arbitrary": "7", "fake_id": "r3"}[fault])
    elif fault == "prior":
        second["prior"] = ["f4"]
    elif fault == "abstain":
        second["expression"] = None
    elif fault == "wrong_sign":
        second["expression"] = second["expression"].replace("add", "subtract", 1)
    calls = AsyncMock(side_effect=[json.dumps(first), TimeoutError() if fault == "timeout" else json.dumps(second)])
    monkeypatch.setattr(ai_monitor, "_assessment", calls)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), context)
    assert calls.await_count == 2
    assert [c.kwargs["name"] for c in calls.await_args_list] == ["calculation_compile", "calculation_audit"]
    for call in calls.await_args_list:
        assert all(x not in call.args[2] for x in ("90", "45", "60", "8%", "supports", "s1"))
        assert "[f5:" in call.args[2]
    assert "8%" not in result.analysis
    if fault:
        assert not result.calculation and result.severity == "info"
    else:
        assert result.severity == "thesis_breaking" and "36.6667%" in result.analysis
        assert [r["quantity"] for r in result.calculation["inputs"]] == ["90", "45", "60", "10"]


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["forecast", "period", "review", "peer", "negated", "unfinished"])
async def test_unsafe_sources_or_non_exits_do_not_trigger_rereads(monkeypatch, problem):
    raw, context = example()
    if problem == "forecast":
        context["event"] = context["event"].replace("showed", "forecast")
    elif problem == "period":
        context["event"] += " These figures mix 2025 and 2026."
    elif problem in {"review", "negated"}:
        context["conditions"] = (*context["conditions"][:2], context["conditions"][2].replace(
            "sell", "review" if problem == "review" else "would not sell"))
    elif problem == "peer":
        raw["scope"] = "peer_results"
    else:
        raw["stage"] = "pending"
    call = AsyncMock()
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), context)
    assert result.severity == "info" and not result.calculation
    call.assert_not_awaited()


def test_structural_completeness_and_presentation_scale_belong_to_the_calculator():
    from app.services.calculation_contract import prepare_contract

    contract = prepare_contract(*example())
    valid = json.dumps(read(op("divide", op("add", "f2", "f4"), op("add", "f1", "f3"))))
    assert contract.confirm(valid, valid)["plan"]["steps"][-1]["operation"] == "percentage"
    for partial in [op("divide", "s1", "s2"), op("divide", "f1", 100), op("divide", "f1", op("add", "f2")),
                    "divide(add(f2,f4),add(f1,f3)) trailing", "divide(add(f2,f4),add(f1,f3)"]:
        with pytest.raises(ValueError):
            contract.confirm(valid, json.dumps(read(partial)))


def test_weighted_rate_is_a_composition_of_reported_bases_and_rates():
    from app.services.calculation_contract import compile_expression

    plan = compile_expression("weighted(f1, f2, f3, f4)", "%")
    assert [s.operation for s in plan.steps] == ["multiply", "multiply", "add", "add", "percentage"]
    assert plan.steps[-2].inputs == ["f1", "f3"]
    with pytest.raises(ValueError):
        compile_expression("weighted(f1, f2, f3)", "%")


@pytest.mark.parametrize("prefix", ["¥", "CHF ", "GHS ", "₹"])
def test_currency_must_cancel_with_the_same_unit_before_reporting_a_ratio(prefix):
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx["conditions"] = ("Suppliers get paid promptly.",
                         "Annual cash cover is cash divided by average supplier debt.",
                         "I sell if annual cash cover falls below 1.5 times.")
    ctx["event"] = (f"The annual report showed cash of {prefix}44 million. "
                    f"Supplier debt opened at {prefix}30 million and closed at {prefix}50 million.")
    contract = prepare_contract(raw, ctx)
    first = json.dumps(read("divide(f1,average(f2,f3))", excluded=[]))
    second = json.dumps(read("divide(f1,average(f3,f2))", excluded=[]))
    result = contract.confirm(first, second)
    assert result["unit"] == "number" and result["results"] == ["1.1"]
    assert result["inputs"][0]["quantity"] == f"{prefix}44 million"
    ctx["event"] = ctx["event"].replace(prefix, "$", 1)
    assert prepare_contract(raw, ctx) is None


@pytest.mark.parametrize("quote,accepted", [
    ("one third", True), ("one third of machines sold", True),
    ("above one third", True), ("below one third", False), ("above one", False),
    ("one third of revenue", False), ("one", False), ("third", False), ("33%", False),
])
def test_a_longer_citation_must_cover_the_same_literal_and_population(quote, accepted):
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx["conditions"] = (*ctx["conditions"][:2], "I sell if the annual return share is above one third of machines sold.")
    raw.update(basis="breach", direction="threatens", condition_ids=["break1", "must1"],
               observation_ids=["fact1", "fact2"],
               measurement=dict(condition_id="break1", metric="annual return share", threshold=quote, operator=">",
                                kind="level", count=1, cadence="year", calculation="ratio", readings=[
                                    dict(fact_id=f"fact{n}", metric="machines", quantity=q, period="", status="actual")
                                    for n, q in [(1, "90"), (1, "45"), (2, "60"), (2, "10")]
                                ]))
    assert bool(prepare_contract(raw, ctx)) == accepted


def test_group_population_is_not_a_weight_and_rates_cannot_swap_bases():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx["event"] = ("The annual report splits machines sold into two separate groups. "
                    "Domestic branches sold 100 machines at 60% returns; overseas sold 50 at 30% returns.")
    contract = prepare_contract(raw, ctx)
    assert json.loads(contract.prompt)["rate_pairs"] == [["f2", "f3"], ["f4", "f5"]]
    assert json.loads(contract.prompt)["group_count_matches_pairs"] == "f1"
    valid = json.dumps(read("weighted(f2,f3,f4,f5)", excluded=["f1"]))
    assert contract.confirm(valid, valid)["results"] == ["50"]
    for expression in ["weighted(f2,f5,f4,f3)", "weighted(f3,f2,f5,f4)"]:
        invalid = json.dumps(read(expression, excluded=["f1"]))
        with pytest.raises(ValueError):
            contract.confirm(invalid, invalid)
    ctx["event"] = ctx["event"].replace("two separate", "three separate")
    assert prepare_contract(raw, ctx) is None


def test_duration_must_actually_match_the_written_divisor():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "I divide cash by monthly costs. Monthly costs are quarterly costs divided by three.",
                           "I exit below six months."),
               event="Quarterly costs were £90 over three months. Cash was £150.")
    contract = prepare_contract(raw, ctx)
    assert json.loads(contract.prompt)["duration_matches_written_divisor"] == "f2"
    reply = json.dumps(read("divide(f3,divide(f1,f2))", excluded=[]))
    assert contract.confirm(reply, reply)["results"] == ["5"]
    ctx["conditions"] = ("", ctx["conditions"][1].replace("three", "four"), ctx["conditions"][2])
    assert prepare_contract(raw, ctx) is None


@pytest.mark.parametrize("status,allowed", [("actual", True), ("other", True), ("forecast", False)])
def test_a_reported_duration_can_be_metadata_but_never_a_forecast(status, allowed):
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "I divide cash by monthly costs. Monthly costs are quarterly costs divided by three.",
                           "I exit below six months."),
               event="Quarterly costs were £90 over three months. Cash was £150.")
    raw.update(basis="breach", direction="threatens", condition_ids=["break1", "must1"],
               observation_ids=["fact1", "fact2"],
               measurement=dict(condition_id="break1", metric="cash", threshold="six months", operator="<",
                                kind="level", count=1, cadence="quarter", calculation="ratio", readings=[
                                    dict(fact_id=f"fact{n}", metric=m, quantity=q, period=p, status=s)
                                    for n, m, q, p, s in [(1, "costs", "£90", "", "actual"),
                                                         (2, "cash", "£150", "", "actual"),
                                                         (1, "duration", "three", "three months", status)]
                                ]))
    assert bool(prepare_contract(raw, ctx)) == allowed
    duration = raw["measurement"]["readings"][-1]
    duration.update(fact_id="must2", period="quarterly", metric="divided by three")
    raw["condition_ids"].append("must2")
    assert bool(prepare_contract(raw, ctx)) == (status == "other")
    duration["quantity"] = "four"
    assert prepare_contract(raw, ctx) is None
    duration["quantity"] = "three"
    raw["measurement"]["readings"][0]["status"] = "other"
    assert prepare_contract(raw, ctx) is None


def test_the_written_rate_scale_is_independent_of_factor_order():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "For annual loss share multiply by two then divide refunds by charges.",
                           "I sell if the annual loss share is above 10%."),
               event="Annual refunds were £7 on charges of £100.")
    contract = prepare_contract(raw, ctx)
    inner = json.dumps(read("divide(multiply(f1,c1),f2)", excluded=[]))
    outer = json.dumps(read("multiply(divide(f1,f2),c1)", excluded=[]))
    for replies in ((inner, outer), (outer, inner), (outer, outer)):
        receipt = contract.confirm(*replies)
        assert receipt["results"] == ["14"] and receipt["unit"] == "%"
        assert receipt["plan"]["steps"][-1]["operation"] == "percentage"


def test_a_reported_formula_can_cite_but_never_invent_a_written_multiplier():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "For annual loss share multiply by two then divide refunds by charges.",
                           "I sell if the annual loss share is above 10%."),
               event="Annual refunds were £7 on charges of £100.")
    raw.update(basis="breach", direction="threatens", condition_ids=["break1", "must1"],
               observation_ids=["fact1"],
               measurement=dict(condition_id="break1", metric="annual loss share", threshold="above 10%",
                                operator=">", kind="level", count=1, cadence="year", calculation="ratio",
                                readings=[dict(fact_id="fact1", metric=m, quantity=q, period="", status="actual")
                                          for m, q in [("refunds", "£7"), ("charges", "£100")]]))
    factor = dict(fact_id="must1", metric="multiply by two", quantity="two", status="other", period="")
    raw["measurement"]["readings"].append(factor)
    assert prepare_contract(raw, ctx)
    raw["measurement"]["readings"][-1] = factor | dict(fact_id="fact1", metric="")
    assert prepare_contract(raw, ctx)
    for change in [dict(quantity="three"), dict(status="actual"), dict(fact_id="break1")]:
        raw["measurement"]["readings"][-1] = factor | change
        assert prepare_contract(raw, ctx) is None


def test_excluded_capacity_must_be_explicitly_inactive_and_never_used():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "Annual orders per active store are orders divided by active stores.",
                           "I sell if annual orders per active store are below 12."),
               event="Annual orders were 300 for 30 active stores. Another 10 stores are under construction.")
    raw.update(basis="breach", direction="threatens", condition_ids=["break1", "must1"],
               observation_ids=["fact1"],
               measurement=dict(condition_id="break1", metric="annual orders per active store", threshold="12",
                                operator="<", kind="level", count=1, cadence="year", calculation="ratio",
                                readings=[dict(fact_id="fact1", metric=m, quantity=q, period="", status="actual")
                                          for m, q in [("orders", "300"), ("stores", "30")]]))
    contract = prepare_contract(raw, ctx)
    right = json.dumps(read("divide(f1,f2)", excluded=["f3"]))
    assert contract.confirm(right, right)["results"] == ["10"]
    wrong = json.dumps(read("divide(f1,add(f2,f3))", excluded=[]))
    with pytest.raises(ValueError):
        contract.confirm(wrong, wrong)
    ctx["event"] = ctx["event"].replace("are under construction", "were added")
    assert prepare_contract(raw, ctx) is None
    raw["observation_ids"].append("fact2")
    assert prepare_contract(raw, ctx) is None


def test_reader_cannot_omit_a_grounded_observation_or_hide_a_qualifier():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx["conditions"] = (*ctx["conditions"][:2], "I sell if the annual return share is above one third of machines sold.")
    raw.update(basis="breach", direction="threatens", condition_ids=["break1", "must1"],
               observation_ids=["fact1", "fact2"],
               measurement=dict(condition_id="break1", metric="annual return share is ... of machines sold",
                                threshold="above one third", operator=">", kind="level", count=1,
                                cadence="year", calculation="ratio", readings=[
                                    dict(fact_id=f"fact{n}", metric="machines", quantity=q, period="", status="actual")
                                    for n, q in [(1, "90"), (1, "45"), (2, "60"), (2, "10")]
                                ]))
    contract = prepare_contract(raw, ctx)
    assert contract
    reply = json.dumps(read("divide(f2,f1)", excluded=["f3", "f4", "f5"]))
    with pytest.raises(ValueError):
        contract.confirm(reply, reply)
    raw["measurement"]["metric"] = "annual return share ... of machines sold"
    assert prepare_contract(raw, ctx) is None


def test_agreement_cannot_override_a_signed_adjustment():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "Annual order share is orders plus signed adjustments divided by capacity.",
                           "I sell if annual order share is below 80%."),
               event="Annual orders were 60, downward adjustments of 5 and capacity of 100.")
    contract = prepare_contract(raw, ctx)
    assert json.loads(contract.prompt)["signed_adjustments"] == {"f2": "negative"}
    correct = json.dumps(read("divide(subtract(f1,f2),f3)", excluded=[]))
    assert contract.confirm(correct, correct)["results"] == ["55"]
    wrong = json.dumps(read("divide(add(f1,f2),f3)", excluded=[]))
    with pytest.raises(ValueError):
        contract.confirm(wrong, wrong)


@pytest.mark.parametrize("kind,metric,accepted", [
    ("increase", "annual return share", True),
    ("level", "annual return share", True),
    ("level", "different return share", False),
])
def test_server_owns_the_metric_type_and_uses_the_complete_definition(kind, metric, accepted):
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx["conditions"] = ("", "Divide annual machines returned by machines sold. That's my annual return share.",
                         "I sell if that share exceeds one third.")
    raw.update(basis="breach", direction="threatens", condition_ids=["must1", "break1"],
               observation_ids=["fact1", "fact2"],
               measurement=dict(condition_id="break1", metric=metric, threshold="one third", operator=">",
                                kind=kind, count=1, cadence="year", calculation="ratio", readings=[
                                    dict(fact_id=f"fact{n}", metric="machines", quantity=q, period="", status="actual")
                                    for n, q in [(1, "90"), (1, "45"), (2, "60"), (2, "10")]
                                ]))
    contract = prepare_contract(raw, ctx)
    assert bool(contract) == accepted
    if accepted:
        assert contract.rule.kind == "level"


def test_relative_decline_uses_previous_period_as_denominator_and_rejects_wrong_window():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "Year-over-year change in quarterly receipts per item.",
                           "I sell on a drop of more than 10% in receipts per item."),
               event="Quarterly receipts rose to $120 from $100 a year earlier. Item sales rose from 20 to 30.")
    contract = prepare_contract(raw, ctx)
    reply = json.dumps(read("change(divide(f1,f4),divide(f2,f3))", excluded=[], prior=["f2", "f3"]))
    assert contract.confirm(reply, reply)["results"] == ["20"]
    wrong = json.dumps(read("change(divide(f2,f3),divide(f1,f4))", excluded=[], prior=["f2", "f3"]))
    with pytest.raises(ValueError):
        contract.confirm(wrong, wrong)
    reverse = json.dumps(read("change(divide(f2,f3),divide(f1,f4))", excluded=[], prior=["f1", "f4"]))
    with pytest.raises(ValueError):
        contract.confirm(reverse, reverse)
    ctx["event"] = ctx["event"].replace("a year earlier", "the preceding quarter")
    assert prepare_contract(raw, ctx) is None


def test_initial_window_requires_exact_duration_coverage():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "In the first 30 days I track the share of available seats sold.",
                           "I sell if the share of seats sold is under 90% in those 30 days."),
               event="Across the first 30 days, 100 seats sold. There were 5 seats available each day for "
                     "the first 10 days and 4 seats for the remaining 20 days.")
    contract = prepare_contract(raw, ctx)
    assert contract is not None
    reply = json.dumps(read("divide(f2,add(multiply(f3,f4),multiply(f5,f6)))", excluded=["f1"]))
    assert contract.confirm(reply, reply)["results"][0].startswith("76.92")
    for wrong in ("divide(f2,add(multiply(f3,f6),multiply(f5,f4)))",
                  "divide(f2,add(multiply(f3,f4),multiply(f5,f4)))"):
        invalid = json.dumps(read(wrong, excluded=["f1"]))
        with pytest.raises(ValueError):
            contract.confirm(invalid, invalid)
    ctx["event"] = ctx["event"].replace("remaining 20", "remaining 15")
    assert prepare_contract(raw, ctx) is None


def test_replacement_cost_proves_baseline_coverage_and_subtraction_order():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("I want to limit the cost of replacement.",
                           "I compare annual cost on replacement contracts against the old contract, less fees.",
                           "I sell if replacement adds over $50 to the annual cost."),
               event="The old contract was $1000 at 2% with two new contracts: $300 at 10% and $700 at 7%. "
                     "Annual fees were $90.")
    contract = prepare_contract(raw, ctx)
    assert contract
    delta = "subtract(add(multiply(f4,f5),multiply(f6,f7)),multiply(f1,f2))"
    answer = json.dumps(read(delta, excluded=["f3", "f8"], prior=["f1", "f2"]))
    assert contract.confirm(answer, answer)["results"] == ["59"]
    for expr, excluded, prior in [
        (delta, ["f3", "f8"], ["f4", "f5"]),
        ("subtract(multiply(f1,f2),add(multiply(f4,f5),multiply(f6,f7)))", ["f3", "f8"], ["f4", "f5", "f6", "f7"]),
        ("subtract(multiply(f6,f7),multiply(f1,f2))", ["f3", "f4", "f5", "f8"], ["f1", "f2"]),
    ]:
        bad = json.dumps(read(expr, excluded, prior))
        with pytest.raises(ValueError):
            contract.confirm(bad, bad)
    ctx["event"] = ctx["event"].replace("two new", "three new")
    assert prepare_contract(raw, ctx) is None


def test_capacity_interruption_is_local_and_cannot_be_ignored_or_added():
    from app.services.calculation_contract import prepare_contract

    raw, ctx = example()
    ctx.update(conditions=("", "In the first 28 days I track the share of available seats sold each night.",
                           "I sell if the share of seats sold is under 80% in those 28 days."),
               event="Across the first 28 days, 105 seats sold. Of 6 seats, 2 were unavailable for the "
                     "first 12 nights. All 6 were available for the remaining 16 nights.")
    contract = prepare_contract(raw, ctx)
    expr = "divide(f2,add(multiply(subtract(f3,f4),f5),multiply(f6,f7)))"
    reply = json.dumps(read(expr, excluded=["f1"]))
    assert contract.confirm(reply, reply)["results"][0].startswith("72.91")
    for base, omit in [("add(f3,f4)", []), ("subtract(f4,f3)", []), ("f3", ["f4"])]:
        bad = json.dumps(read(expr.replace("subtract(f3,f4)", base), excluded=["f1", *omit]))
        with pytest.raises(ValueError):
            contract.confirm(bad, bad)
    report = ctx["event"]
    ctx["event"] = report.replace("were unavailable", "were available and the rest unavailable")
    assert prepare_contract(raw, ctx) is None
    ctx["event"] = report
    ctx["event"] = ctx["event"].replace("All 6", "All 8")
    assert prepare_contract(raw, ctx) is None

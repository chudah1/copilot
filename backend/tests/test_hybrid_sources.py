"""Agreement cannot turn mismatched source periods, units or revisions into a breach."""
import json

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.verification import verify
from tests.test_hybrid_adversarial import annual_margin
from tests.test_plan_reconstruction import formula
from tests.test_written_calculations import proposal


async def agreed(raw, ctx, expression):
    """Give both readers the same interpretation, including on the original semantic path."""
    measurement = raw["measurement"]
    if isinstance(expression, tuple):
        tests = [dict(period=p, expression=e)
                 for p, e in zip(("current", "prior"), expression, strict=True)]
    else:
        tests = [dict(period="single", expression=expression)]

    async def read(prompt, *, name):
        answer = dict(intent="exit", scope_matches=True, tests=tests)
        if name == "numerical_audit":
            answer.update(limit_id="c1", operator=measurement["operator"], kind=measurement["kind"])
        return json.dumps(answer)

    return await verify(raw, ctx, read)


@pytest.mark.parametrize("fault", ["reversed", "same_year", "crossed_bases"])
async def test_agreement_does_not_establish_current_and_prior_periods(fault):
    raw, ctx = annual_margin()
    levels = ("divide(f1,f2)", "divide(f3,f4)")
    if fault == "reversed":
        # The margin rose from 12% to 15%, but both readers say it fell.
        ctx["event"] = ctx["event"].replace("This year", "Prior year").replace("Last year", "This year")
    elif fault == "same_year":
        ctx["event"] = ctx["event"].replace("Last year", "This year")
    else:
        # Identical revenue amounts conceal use of the wrong year's denominator.
        raw["plan"]["steps"][0]["inputs"][1] = "r4"
        raw["plan"]["steps"][1]["inputs"][1] = "r2"
        levels = ("divide(f1,f4)", "divide(f3,f2)")
    result = await agreed(raw, ctx, levels)
    assert result.severity != "thesis_breaking" and result.calculation is None


@pytest.mark.parametrize("definition,report,readings,threshold", [
    ("I track the fraction of energy delivered against our target.",
     "We delivered 3 MWh against a target of 3000 kWh.", [(1, "3"), (1, "3000")], "70%"),
    ("I track the share of capacity actually staffed.",
     "We staffed 5 hours of the planned 240 minutes.", [(1, "5"), (1, "240")], "80%"),
], ids=["energy", "duration"])
async def test_ratio_must_use_a_common_unit_before_comparison(definition, report, readings, threshold):
    raw, ctx = proposal(definition, f"I sell if coverage is below {threshold}.", report, readings, threshold)
    raw["plan"] = formula("percentage r1 r2")
    result = await agreed(raw, ctx, "divide(f1,f2)")
    assert result.severity != "thesis_breaking" and result.calculation is None


async def test_kilograms_cannot_be_added_as_tonnes():
    raw, ctx = proposal(
        "I track combined shipping weight in tonnes.", "I sell if weight is above 80 tonnes.",
        "We delivered 40 tonnes and 50 kg.", [(1, "40"), (1, "50")], "80 tonnes", operator=">",
    )
    raw["plan"] = formula("add r1 r2")
    result = await agreed(raw, ctx, "add(f1,f2)")
    assert result.severity != "thesis_breaking" and result.calculation is None


@pytest.mark.parametrize("change", ["Correction: expenses were $40.", "Those figures have been withdrawn."])
async def test_agreement_cannot_ignore_a_correction_outside_the_cited_sentences(change):
    raw, ctx = proposal(
        "I track actual expense as a share of revenue.", "I sell if this is above 60%.",
        f"Expenses were $75. Revenue was $100. {change}",
        [(1, "$75"), (2, "$100")], "60%", operator=">",
    )
    raw["plan"] = formula("percentage r1 r2")
    result = await agreed(raw, ctx, "divide(f1,f2)")
    assert result.severity != "thesis_breaking" and result.calculation is None


async def test_written_fraction_remains_an_exact_percentage_limit():
    raw, ctx = proposal(
        "I track returns divided by shipments.", "I sell if this is above one third.",
        "We recorded 40 returns against 100 shipments.", [(1, "40"), (1, "100")], "one third", operator=">",
    )
    raw["plan"] = formula("percentage r1 r2")
    result = await agreed(raw, ctx, "divide(f1,f2)")
    assert result.severity == "thesis_breaking"
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert (receipt.threshold, receipt.unit, receipt.results) == ("one third", "%", ["40"])


@pytest.mark.parametrize("frequency,unit,valid", [
    ("month", "motor", True), ("week", "motor", False), ("month", "generator", False),
])
async def test_repeated_price_bases_have_to_cancel_in_each_period(frequency, unit, valid):
    raw, ctx = proposal(
        "Compare total fixed lease payments for the same equipment fleet at old and renewed prices.",
        "I sell on an increase of more than 12% in total lease payments.",
        f"Our fleet of 18 motors now costs $42 per {unit} per {frequency}, previously $35. "
        "We also renewed 20 pumps at $49 per pump per month, previously $40.",
        [(1, "18"), (1, "$42"), (1, "$35"), (2, "20"), (2, "$49"), (2, "$40")],
        "12%", kind="increase", operator=">",
    )
    raw["plan"] = formula("multiply r1 r2", "multiply r4 r5", "add s1 s2",
                          "multiply r1 r3", "multiply r4 r6", "add s4 s5", "change s3 s6")
    result = await agreed(raw, ctx, ("add(multiply(f1,f2),multiply(f4,f5))",
                                     "add(multiply(f1,f3),multiply(f4,f6))"))
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"][0].startswith("21.3986")


@pytest.mark.parametrize("exit_text,rate,valid", [
    ("I’ll sell below that rate.", "18", True),
    ("I sell below that rate.", "20", False),
    ("I sell below that rate.", "23", False),
    ("I will review below that rate.", "18", False),
    ("I sell below that rate only if debt also rises.", "18", False),
    ("I sell below that volume.", "18", False),
    ("I sell below that rate. I also sell above 50% churn.", "18", False),
])
async def test_exit_citing_a_single_written_target(exit_text, rate, valid):
    raw, ctx = proposal(
        "The completion rate must stay at least 20%.",
        exit_text, f"Of 100 enrolled customers, {rate} completed the course.",
        [(1, rate), (1, "100")], "20%", operator=">=",
    )
    raw["measurement"].update(condition_id="must1", metric="completion rate")
    raw["plan"] = formula("percentage r1 r2")
    async def reader(prompt, *, name):
        assert name == "numerical_audit"
        return json.dumps(dict(intent="exit", scope_matches=True, limit_id="c1", operator="<",
                               kind="level", tests=[dict(period="single", expression="divide(f2,f1)")]))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) == valid
    if valid:
        assert result.calculation["operator"] == "<"
        assert "20%" in result.calculation["condition"] and exit_text in result.calculation["condition"]


@pytest.mark.parametrize("prior,valid", [("13%", True), ("12%", False), ("11%", False)])
async def test_reported_and_calculated_rates_can_be_compared_in_points(prior, valid):
    raw, ctx = proposal(
        "I track the share of bookings cancelled each year.",
        "I sell on a decline of more than 200 bp in the annual cancellation rate.",
        f"This year we had 35 cancellations across 350 bookings. Last year the cancellation rate was {prior}.",
        [(1, "35"), (1, "350"), (2, prior)], "200 bp", operator=">", kind="decrease",
    )
    raw["measurement"].update(cadence="year")
    raw["plan"] = formula("percentage r1 r2", "points s1 r3")
    result = await agreed(raw, ctx, ("divide(f1,f2)", "f3"))
    assert bool(result.calculation) == valid
    if valid:
        assert result.calculation["results"] == ["3"]


@pytest.mark.parametrize("unit,valid", [("kg", True), ("tonnes", False)])
async def test_money_per_physical_unit_checks_the_actual_dimension(unit, valid):
    raw, ctx = proposal(
        "For every shipment I divide sales less commissions by shipped weight.",
        "I sell below NT$9 per kg.",
        f"The final invoice showed NT$650 of revenue and NT$70 in commissions. We shipped 70 {unit}.",
        [(1, "NT$650"), (1, "NT$70"), (2, f"70 {unit}")], "NT$9 per kg",
    )
    raw["plan"] = formula("subtract r1 r2", "divide s1 r3")
    result = await agreed(raw, ctx, "divide(subtract(f1,f2),f3)")
    assert bool(result.calculation) == valid


@pytest.mark.parametrize("cadence,heading,valid", [
    ("annual", "In Q3", False), ("quarterly", "For the full year", False),
    ("annual", "For the full year", True), ("quarterly", "In Q3", True),
])
async def test_an_explicit_reporting_window_cannot_be_substituted(cadence, heading, valid):
    raw, ctx = proposal(
        f"I track the {cadence} share of sales spent on repairs.",
        f"I sell if the {cadence} repair ratio exceeds 15%.",
        f"{heading}, repair bills came to $43 on sales of $200.",
        [(1, "$43"), (1, "$200")], "15%", operator=">",
    )
    raw["plan"] = formula("percentage r1 r2")
    result = await agreed(raw, ctx, "divide(f1,f2)")
    assert bool(result.calculation) is valid


@pytest.mark.parametrize("first,second,valid", [
    ("Q1", "Q2", False), ("Q2", "Q1", True), ("Q4", "Q2", False),
    ("previous fiscal year", "current fiscal year", False),
    ("current fiscal year", "previous fiscal year", True),
])
async def test_report_headings_determine_comparison_order(first, second, valid):
    quarterly = first.startswith("Q")
    cadence = "quarter" if quarterly else "year"
    raw, ctx = proposal(
        f"I track operating profit over sales each {cadence}.",
        f"I sell if the margin falls by more than 10% {cadence} over {cadence}.",
        f"In {first}, profit was $15 on sales of $100. In {second}, profit was $19 on sales of $100.",
        [(1, "$15"), (1, "$100"), (2, "$19"), (2, "$100")],
        "10%", kind="decrease", operator=">",
    )
    raw["measurement"].update(cadence=cadence, calculation="change")
    raw["plan"] = formula("divide r1 r2", "divide r3 r4", "change s1 s2")
    result = await agreed(raw, ctx, ("divide(f1,f2)", "divide(f3,f4)"))
    assert bool(result.calculation) is valid


@pytest.mark.parametrize("label,valid", [("calendar year", True), ("prior calendar year", False)])
async def test_reporting_label_can_omit_only_introductory_words(label, valid):
    raw, ctx = proposal(
        "I measure annual refunds as a share of fees.", "I sell above 7%.",
        "During the calendar year, refunds were $9 and fees were $110.",
        [(1, "$9"), (1, "$110")], "7%", operator=">",
    )
    raw["plan"] = formula("percentage r1 r2")
    for reading in raw["measurement"]["readings"]:
        reading["period"] = "During the calendar year"

    async def audit(prompt, *, name):
        return json.dumps(dict(intent="exit", scope_matches=True, limit_id="c1", operator=">", kind="level",
                               tests=[dict(period=label, expression="divide(f1,f2)")]))

    result = await verify(raw, ctx, audit)
    assert bool(result.calculation) is valid


@pytest.mark.parametrize("rebates,expression,valid", [
    (15, "divide(subtract(f1,f2),f3)", True),
    (16, "divide(subtract(f1,f2),f3)", False),  # 32 / 8,000 = 40 bp exactly
    (17, "divide(subtract(f1,f2),f3)", False),
    (15, "divide(add(f1,f2),f3)", False),
    (15, "divide(subtract(f1,f2),f2)", False),
])
async def test_basis_point_level_compares_a_ratio_not_a_movement(rebates, expression, valid):
    raw, ctx = proposal(
        "I divide processing fees less rebates by the value of tickets sold.",
        "I sell if the annual net fee rate exceeds 40 basis points.",
        f"For the year processing fees were $48, rebates were ${rebates} and ticket sales were $8,000.",
        [(1, "$48"), (1, f"${rebates}"), (1, "$8,000")], "40 basis points", operator=">",
    )
    raw["measurement"]["cadence"] = "year"
    raw["plan"] = formula("subtract r1 r2", "percentage s1 r3")
    result = await agreed(raw, ctx, expression)
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["threshold"] == "40 basis points"
        assert result.calculation["unit"] == "%"
        assert result.calculation["results"] == ["0.4125"]


@pytest.mark.parametrize("exclusion,valid", [
    ("never activated", True), ("never upgraded", False),
    ("never activated, but this estimate is provisional", False),
])
async def test_negated_population_is_not_a_negated_result(exclusion, valid):
    raw, ctx = proposal(
        "I measure paid renewals among trials, excluding accounts that never activated.",
        "I sell if the renewal rate falls below 65%.",
        f"We recorded 500 trials, of which 100 {exclusion}. We had 240 paid renewals.",
        [(2, "240"), (1, "500"), (1, "100")], "65%",
    )
    raw["plan"] = formula("subtract r2 r3", "percentage r1 s1")
    result = await agreed(raw, ctx, "divide(f3,subtract(f1,f2))")
    assert bool(result.calculation) is valid

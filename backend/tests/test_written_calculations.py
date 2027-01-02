"""Exercise the same source-to-decision path as monitoring, with independent reads."""
import json
from unittest.mock import AsyncMock

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.calculation_rules import compile_rules
from app.services.verification import verify


def proposal(definition, exit_text, report, readings, threshold, *, kind="level", operator="<"):
    conditions = ("I rely on this operation.", definition, exit_text)
    context = dict(conditions=conditions, calculation_rules=compile_rules(conditions), event=report)
    raw = dict(scope="direct", stage="completed", basis="breach", direction="threatens",
               trigger="decisive", condition_ids=["must1", "break1"],
               observation_ids=sorted({f"fact{i}" for i, _ in readings}), plan=None,
               analysis="An unverified result of 999%.",
               measurement=dict(condition_id="break1", metric="reported rate", threshold=threshold,
                                operator=operator, kind=kind, cadence="quarter", count=1, calculation="ratio",
                                readings=[dict(fact_id=f"fact{i}", quantity=q, status="actual", period="",
                                               metric="reported amount") for i, q in readings]))
    return raw, context


def reading(expression):
    tests = ([dict(period=p, expression=e) for p, e in zip(("current", "prior"), expression, strict=True)]
             if isinstance(expression, tuple) else [dict(period="single", expression=expression)])
    return json.dumps(dict(intent="exit", scope_matches=True,
                           tests=tests))


async def check(raw, ctx, formula, second=None):
    reader = AsyncMock(side_effect=[reading(formula), reading(second or formula)])
    result = await verify(raw, ctx, reader)
    assert "999" not in result.analysis
    assert reader.await_count <= 2
    return result


@pytest.mark.parametrize("currency,threshold,unit", [
    ("CHF ", "CHF 3.50", "CHF"), ("¥", "¥3.50", "¥"), ("R$", "BRL 3.50", "BRL"),
    ("€", "350 euro cents", "€"),
])
async def test_net_unit_price_preserves_currency_and_written_limit(currency, threshold, unit):
    raw, ctx = proposal(
        "Track net receipts per parcel after fees.",
        f"I sell if net receipts fall below {threshold} per parcel.",
        f"Receipts were {currency}460 before fees of {currency}130. We delivered 100 parcels.",
        [(1, currency + "460"), (1, currency + "130"), (2, "100")], threshold + " per parcel",
    )
    formula = "divide(subtract(f1,f2),f3)"
    result = await check(raw, ctx, formula)
    assert result.severity == "thesis_breaking"
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert (receipt.results, receipt.unit, receipt.unit_label) == (["3.3"], unit, "per parcel")
    assert receipt.threshold == threshold + " per parcel"
    assert unit in result.analysis
    ctx["event"] = ctx["event"].replace("100 parcels", "100 employees")
    assert not (await check(raw, ctx, formula)).calculation


@pytest.mark.parametrize("scale", ["thousand", "1,000"])
async def test_pooled_count_rate_uses_only_the_investors_scale(scale):
    raw, ctx = proposal(
        "Pool all branch incidents and visits before calculating the rate.",
        f"I sell if the rate exceeds 7 incidents per {scale}.",
        "East recorded 5 incidents in 400 visits. West recorded 3 incidents in 600 visits.",
        [(1, "5"), (1, "400"), (2, "3"), (2, "600")], f"7 incidents per {scale}", operator=">",
    )
    formula = "divide(add(f1,f3),add(f2,f4))"
    result = await check(raw, ctx, formula)
    assert result.severity == "thesis_breaking"
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert (receipt.results, receipt.unit_label, receipt.scale) == (["8"], "incidents per thousand", 1000)
    assert not (await check(raw, ctx, "divide(add(f1,f3),add(f2,f2,f4))")).calculation
    assert not (await check(raw, ctx, "add(divide(f1,f2),divide(f3,f4))")).calculation
    assert not (await check(raw, ctx, "divide(add(f2,f4),add(f1,f3))")).calculation
    assert not (await check(raw, ctx, "divide(add(f1,f4),add(f2,f3))")).calculation
    mismatched = dict(ctx, event=ctx["event"].replace("600 visits", "600 employees"))
    assert not (await check(raw, mismatched, formula)).calculation
    why, definition, stop = ctx["conditions"]
    for invalid in [(why, definition, stop[:-1] + " dollars."),
                    (why, definition + " Count incidents per million.", stop)]:
        assert not (await check(raw, dict(ctx, conditions=invalid), formula)).calculation
    ctx["event"] = ctx["event"].replace("5 incidents", "5 incidents per thousand")
    assert not (await check(raw, ctx, formula)).calculation


@pytest.mark.parametrize("link,verified", [
    ("Those shipments", True), ("Other shipments", False), ("Those orders", False),
    ("Those shipments in the previous quarter", False), ("Those shipments to Europe only", False),
])
async def test_price_population_needs_a_source_link_between_different_names(link, verified):
    raw, ctx = proposal(
        "Track net receipts per parcel after fees.",
        "I sell if net receipts fall below CAD 4 per shipment.",
        f"We sold 120 parcels for C$500. {link} incurred C$50 in fees.",
        [(1, "120"), (1, "C$500"), (2, "C$50")], "CAD 4 per shipment",
    )
    result = await check(raw, ctx, "divide(subtract(f2,f3),f1)")
    assert bool(result.calculation) is verified
    if verified:
        ctx["event"] = ctx["event"].replace("C$500.", "C$500 but consolidated them into fewer shipments.")
        assert not (await check(raw, ctx, "divide(subtract(f2,f3),f1)")).calculation


def rates(limit="35 basis points"):
    return proposal(
        "Compare annual collections divided by billings year over year.",
        f"I sell if the collection rate drops by more than {limit} year over year.",
        "Annual collections went from $8 million to $9 million. Billings went from $100 million "
        "to $120 million over the same period.",
        [(1, "$8 million"), (1, "$9 million"), (2, "$100 million"), (2, "$120 million")],
        limit, kind="decrease", operator=">",
    )


@pytest.mark.parametrize("limit,breach", [
    ("35 basis points", True), ("0.49 percentage points", True),
    ("50 basis points", False), ("0.5 percentage points", False),
])
async def test_derived_rate_difference_is_not_relative_change(limit, breach):
    result = await check(*rates(limit), ("divide(f2,f4)", "divide(f1,f3)"))
    assert (result.severity == "thesis_breaking") is breach
    if breach:
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert (receipt.results, receipt.unit, receipt.kind) == (["0.5"], "points", "decrease")
        assert receipt.plan.steps[-1].operation == "points"


async def test_relative_change_compares_adjusted_results_across_two_periods():
    raw, ctx = proposal(
        "Compare annual net receipts per visit, excluding taxes.",
        "A year-on-year decline of over 8% in that figure would change my mind.",
        "We earned $160 in ticket receipts this year versus $150 a year ago. "
        "Taxes were $22 versus $20. Attendance rose to 150 from 120.",
        [(1, "$160"), (1, "$150"), (2, "$22"), (2, "$20"), (3, "150"), (3, "120")],
        "8%", kind="decrease", operator=">",
    )
    formula = ("divide(subtract(f1,f3),f5)", "divide(subtract(f2,f4),f6)")
    result = await check(raw, ctx, formula)
    assert result.severity == "thesis_breaking"
    assert result.calculation["results"][0].startswith("15.0769")
    swapped = (formula[0].replace("f5", "f6"), formula[1].replace("f6", "f5"))
    assert not (await check(raw, ctx, swapped)).calculation


@pytest.mark.parametrize("fault", ["different_source", "mixed_period", "not_reported", "missing", "wrong_order"])
async def test_rejects_unproven_change_even_if_the_number_looks_plausible(fault):
    raw, ctx = rates()
    formula = ("divide(f2,f4)", "divide(f1,f3)")
    audit = formula
    if fault == "different_source":
        audit = ("divide(f2,f3)", "divide(f1,f4)")
    if fault == "mixed_period":
        ctx["event"] = ctx["event"].replace("over the same period", "in the prior quarter")
    if fault == "not_reported":
        ctx["event"] = ctx["event"].replace("Billings went", "Billings are forecast to go")
    if fault == "missing":
        raw["measurement"]["readings"][0]["quantity"] = "$81 million"
    if fault == "wrong_order":
        formula = audit = ("divide(f4,f2)", "divide(f3,f1)")
    result = await check(raw, ctx, formula, audit)
    assert result.severity == "warning" and not result.calculation


async def test_textual_note_is_not_an_operand_and_an_omitted_amount_is_not_zero():
    raw, ctx = proposal(
        "Only completed jobs count towards the completion rate.",
        "I sell if the quarterly completion rate falls below 85%.",
        "This quarter 10,250 jobs were scheduled. We cancelled 2,050. All other jobs were completed.",
        [(1, "10,250"), (2, "2,050"), (3, "")], "85%",
    )
    raw["measurement"]["readings"][2]["metric"] = "All other jobs were completed."
    formula = "divide(subtract(f1,f2),f1)"
    result = await check(raw, ctx, formula)
    assert result.severity == "thesis_breaking" and result.calculation["results"] == ["80"]
    assert len(result.calculation["inputs"]) == 2
    raw["measurement"]["readings"][1]["quantity"] = ""
    assert not (await check(raw, ctx, formula)).calculation


async def test_elided_unit_in_a_direct_comparison_is_not_an_invented_conversion():
    raw, ctx = proposal(
        "I measure water drawn per outlet in cubic metres.",
        "I sell if that figure exceeds 3 cubic metres per outlet.",
        "Remaining capacity was 200 cubic metres, down from 750 at the start of the year. "
        "We operated 100 outlets.",
        [(1, "200 cubic metres"), (1, "750 cubic metres"), (2, "100 outlets")], "3 cubic metres per outlet",
        operator=">",
    )
    formula = "divide(subtract(f2,f1),f3)"
    result = await check(raw, ctx, formula)
    assert result.severity == "thesis_breaking"
    assert result.calculation["results"] == ["5.5"]
    assert result.calculation["inputs"][1]["quantity"] == "750"
    ctx["event"] = ctx["event"].replace("750 at", "750 gallons at")
    assert not (await check(raw, ctx, formula)).calculation


async def test_each_side_of_a_rate_needs_its_own_period_proof():
    raw, ctx = rates()
    ctx["event"] = ctx["event"].split(". ")[0] + ". Billings were $100 million this year and $120 million last year."
    result = await check(raw, ctx, ("divide(f2,f4)", "divide(f1,f3)"))
    assert not result.calculation


@pytest.mark.parametrize("formula", [
    "decrease(divide(f2,f4),divide(f1,f3))",
    ("change(f2,f4)", "divide(f1,f3)"),
    ("divide(f2,f4),f1", "divide(f1,f3)"),
    ("divide(f2,f4)", "divide(f1,f3),f2"),
])
async def test_reader_cannot_supply_or_override_the_written_comparison(formula):
    assert not (await check(*rates(), formula)).calculation


@pytest.mark.parametrize("basis", ["employees", "free subscribers", "trial subscribers", "tonnes"])
async def test_denominator_label_cannot_be_borrowed_from_the_limit(basis):
    raw, ctx = proposal(
        "I follow quarterly revenue per paying subscriber.",
        "I sell if quarterly revenue per paying subscriber drops below $100.",
        f"The company reported $1,000 of quarterly revenue. It had 20 {basis}. It had 4 paying subscribers.",
        [(1, "$1,000"), (2, "20")], "$100",
    )
    assert not (await check(raw, ctx, "divide(f1,f2)")).calculation


@pytest.mark.parametrize("population,expected", [
    ("20 paying subscribers this quarter", True),
    ("paying subscribers totalled 20", True),
    ("20 paying subscribers in the preceding quarter", False),
])
async def test_count_needs_the_same_period_as_revenue(population, expected):
    raw, ctx = proposal(
        "I follow quarterly revenue per paying subscriber.",
        "I sell if quarterly revenue per paying subscriber drops below $100.",
        f"This quarter revenue was $1,000. The report showed {population}.",
        [(1, "$1,000"), (2, "20")], "$100",
    )
    assert bool((await check(raw, ctx, "divide(f1,f2)")).calculation) is expected


async def test_an_opening_population_can_anchor_movements_in_the_closing_balance():
    raw, ctx = proposal(
        "I divide sales by the average of opening and closing active presses.",
        "I sell if quarterly sales per active press drop below $100.",
        "We began the quarter with 10 active presses. We installed 2 and retired 1. Sales totalled $1,000.",
        [(1, "10"), (2, "2"), (2, "1"), (3, "$1,000")], "$100",
    )
    formula = "divide(f4,average(f1,subtract(add(f1,f2),f3)))"
    assert (await check(raw, ctx, formula)).calculation


async def test_series_shares_only_the_physical_unit_not_the_scale_or_the_clock():
    raw, ctx = proposal(
        "I track average daily output across all days of the quarter.",
        "More than 40 thousand widgets a day in one quarter is enough for me to sell.",
        "In the 90-day quarter we made 1.5 million widgets in the first month, "
        "900 thousand in the second and 1.3 million in the third.",
        [(1, "90-day"), (1, "1.5 million widgets"), (1, "900 thousand widgets"),
         (1, "1.3 million widgets")], "40 thousand widgets a day", operator=">",
    )
    formula = "divide(add(f2,f3,f4),f1)"
    result = await check(raw, ctx, formula)
    assert result.calculation["unit_label"] == "widgets per day"
    assert result.calculation["results"][0].startswith("41111.11")
    assert result.calculation["inputs"][2]["quantity"] == "900 thousand"
    ctx["event"] = ctx["event"].replace("900 thousand in", "900 thousand litres in")
    assert not (await check(raw, ctx, formula)).calculation


async def test_per_item_count_excludes_an_explicit_subset_but_not_an_unrelated_count():
    raw, ctx = proposal(
        "Compare revenue with occupied rooms only, excluding vacant rooms.",
        "I sell if quarterly revenue per occupied room falls below $100.",
        "Quarterly revenue came to $7,100. We had 100 rooms, of which 20 were vacant.",
        [(1, "$7,100"), (2, "100 rooms"), (2, "20")], "$100",
    )
    formula = "divide(f1,subtract(f2,f3))"
    assert (await check(raw, ctx, formula)).calculation
    ctx["event"] = ctx["event"].replace("of which", "and separately")
    assert not (await check(raw, ctx, formula)).calculation

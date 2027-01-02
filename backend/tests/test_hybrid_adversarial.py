"""Offline, adversarial checks against the same reader boundary used in monitoring."""
import json
from unittest.mock import AsyncMock

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.verification import verify
from tests.test_written_calculations import proposal

LIMIT = "USD 840 per kiln"
FORMULA = "divide(subtract(f1,f2),f3)"


def kiln_sales(*, revenue="USD 92,000", rebate="USD 10,000", volume="We delivered 100 kilns.",
               threshold=LIMIT, comparison="below"):
    raw, ctx = proposal(
        "Deduct rebates from quarterly revenue and divide by the number of kilns delivered.",
        f"I sell if this is {comparison} {threshold}.",
        f"This quarter we recorded {revenue} of revenue before {rebate} in rebates. {volume}",
        [(1, revenue), (1, rebate), (2, "100")], threshold,
    )
    raw["plan"] = dict(steps=[dict(operation="subtract", inputs=["r1", "r2"]),
                              dict(operation="divide", inputs=["s1", "r3"])], outputs=["s2"])
    return raw, ctx


async def run(raw, ctx, *, expression=FORMULA, **changes):
    audit = dict(intent="exit", scope_matches=True, limit_id="c1", operator="<", kind="level",
                 tests=[dict(period="single", expression=expression)])
    reader = AsyncMock(return_value=json.dumps(audit | changes))
    result = await verify(raw, ctx, reader)
    assert "999%" not in result.analysis
    calls = [call.kwargs["name"] for call in reader.await_args_list]
    assert calls in ([], ["numerical_audit"])
    return result, reader


async def test_verified_receipt_uses_source_ids_even_if_classifier_reorders_readings():
    raw, ctx = kiln_sales()
    raw["measurement"]["readings"].reverse()
    raw["plan"]["steps"][0]["inputs"] = ["r3", "r2"]
    raw["plan"]["steps"][1]["inputs"] = ["s1", "r1"]
    result, reader = await run(raw, ctx)
    reader.assert_awaited_once()
    prompt = reader.await_args.args[0]
    assert raw["analysis"] not in prompt and '"r3"' not in prompt
    assert result.severity == "thesis_breaking"
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert (receipt.results, receipt.unit, receipt.unit_label) == (["820"], "USD", "per kiln")
    assert (receipt.threshold, receipt.operator, receipt.condition) == (LIMIT, "<", ctx["conditions"][2])


@pytest.mark.parametrize("revenue,breach", [
    ("USD 93,999.99", True), ("USD 94,000", False), ("USD 94,000.01", False),
])
async def test_strict_boundary_uses_unrounded_value(revenue, breach):
    result, _ = await run(*kiln_sales(revenue=revenue))
    assert (result.severity == "thesis_breaking") is breach
    assert (result.calculation is not None) is breach


@pytest.mark.parametrize("change", [
    dict(limit_id="c2"), dict(operator="<="), dict(kind="decrease"),
    dict(tests=[dict(period="prior", expression=FORMULA)]),
    dict(expression="divide(subtract(f2,f1),f3)"),
    dict(expression="divide(subtract(f1,f2,f2),f3)"),
    dict(expression="divide(average(f1,f2),f3)"),
], ids=["limit", "inclusive", "movement", "period", "reversed", "doubled", "same-value"])
async def test_conflicting_audit_cannot_promote_even_an_identical_answer(change):
    # Difference and average both produce 62,000. Only the difference is written.
    result, reader = await run(*kiln_sales(revenue="USD 93,000", rebate="USD 31,000"), **change)
    reader.assert_awaited_once()
    assert result.severity == "warning" and result.calculation is None


async def test_auditor_rejects_competitor_volume():
    raw, ctx = kiln_sales(volume="A competitor delivered 100 kilns.")
    result, reader = await run(raw, ctx, intent="insufficient", scope_matches=False, tests=[])
    reader.assert_awaited_once()
    assert result.severity == "warning" and result.calculation is None


@pytest.mark.parametrize("case", [
    dict(rebate="EUR 10,000"),
    dict(volume="We expect to deliver 100 kilns."),
    dict(volume="Last quarter we delivered 100 kilns."),
    dict(volume="We delivered 100 generators."),
    dict(threshold="USD 840 per kiln per hour"),
    dict(comparison="above"),
], ids=["currency", "forecast", "period", "population", "compound-unit", "direction"])
async def test_agreement_cannot_override_the_sources(case):
    result, _ = await run(*kiln_sales(**case))
    assert result.severity != "thesis_breaking" and result.calculation is None


@pytest.mark.parametrize("threshold", [
    "USD 940 per kiln", "EUR 840 per kiln", "USD 840 per generator", "USD 840 per kiln per day",
])
async def test_classifier_cannot_rewrite_the_written_limit(threshold):
    raw, ctx = kiln_sales()
    raw["measurement"]["threshold"] = threshold
    result, _ = await run(raw, ctx)
    assert result.severity != "thesis_breaking" and result.calculation is None


async def test_duplicate_citation_cannot_turn_the_same_revenue_into_a_deduction():
    raw, ctx = kiln_sales()
    raw["measurement"]["readings"][1]["quantity"] = "USD 92,000"
    result, _ = await run(raw, ctx, expression="divide(subtract(f1,f1),f3)")
    assert result.severity != "thesis_breaking" and result.calculation is None


async def test_an_amount_elsewhere_in_the_report_does_not_fix_a_false_citation():
    raw, ctx = kiln_sales()
    raw["measurement"]["readings"][2]["fact_id"] = "fact1"
    result, _ = await run(raw, ctx)
    assert result.severity != "thesis_breaking" and result.calculation is None


async def test_no_exit_after_the_investor_changes_their_mind():
    raw, ctx = kiln_sales()
    why, definition, stop = ctx["conditions"]
    # Simulate a stale stored rule from before the edit.
    ctx["conditions"] = (why, definition, stop.replace("I sell", "I only review"))
    result, _ = await run(raw, ctx)
    assert result.severity != "thesis_breaking" and result.calculation is None


def annual_margin():
    raw, ctx = proposal(
        "I track annual operating margin, operating profit divided by revenue.",
        "I sell if operating margin declines by more than 15% year over year.",
        "This year operating profit was $12 million on $100 million of revenue. "
        "Last year operating profit was $15 million on $100 million of revenue.",
        [(1, "$12 million"), (1, "$100 million"), (2, "$15 million"), (2, "$100 million")],
        "15%", kind="decrease", operator=">",
    )
    raw["measurement"].update(cadence="year", calculation="change")
    raw["plan"] = dict(steps=[dict(operation="divide", inputs=["r1", "r2"]),
                              dict(operation="divide", inputs=["r3", "r4"]),
                              dict(operation="change", inputs=["s1", "s2"])], outputs=["s3"])
    return raw, ctx


@pytest.mark.parametrize("current,prior,valid", [
    ("divide(f1,f2)", "divide(f3,f4)", True),
    ("divide(f3,f4)", "divide(f1,f2)", False),
    ("divide(f1,f4)", "divide(f3,f2)", False),  # Identical revenue, wrong source periods.
], ids=["relative-decline", "reversed", "swapped-denominators"])
async def test_margin_decrease_must_use_each_years_own_inputs(current, prior, valid):
    result, reader = await run(*annual_margin(), kind="decrease", operator=">", tests=[
        dict(period="current", expression=current), dict(period="prior", expression=prior),
    ])
    reader.assert_awaited_once()
    if valid:
        assert result.severity == "thesis_breaking"
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert (receipt.results, receipt.kind, receipt.unit) == (["20"], "decrease", "%")
    else:
        assert result.severity == "warning" and result.calculation is None


@pytest.mark.parametrize("failure", [TimeoutError(), '{"intent":"exit"'], ids=["timeout", "malformed"])
async def test_failed_audit_does_not_retry_or_publish_the_proposal(failure):
    reader = AsyncMock(side_effect=[failure])
    result = await verify(*annual_margin(), reader)
    reader.assert_awaited_once()
    assert reader.await_args.kwargs["name"] == "numerical_audit"
    assert result.severity == "warning" and result.calculation is None
    assert "999%" not in result.analysis


@pytest.mark.parametrize("unit,valid", [("kg", True), ("tonnes", False)])
async def test_output_per_input_unit_must_match_the_report(unit, valid):
    raw, ctx = proposal(
        "Divide finished units by the combined weight of inputs.",
        "I sell if production drops below 20 units a kg.",
        f"We made 480 units using 18 {unit} in one batch and 12 {unit} in another.",
        [(1, "480 units"), (1, f"18 {unit}"), (1, f"12 {unit}")], "20 units a kg",
    )
    raw["plan"] = dict(steps=[dict(operation="add", inputs=["r2", "r3"]),
                              dict(operation="divide", inputs=["r1", "s1"])], outputs=["s2"])
    result, _ = await run(raw, ctx, expression="divide(f1,add(f2,f4))")
    assert bool(result.calculation) == valid
    if valid:
        assert result.calculation["results"] == ["16"]
        assert result.calculation["unit_label"] == "units a kg"


@pytest.mark.parametrize("period,valid", [("single", True), ("March quarter", True), ("June quarter", False)])
async def test_sole_period_accepts_only_a_corroborated_label(period, valid):
    raw, ctx = proposal(
        "Count confirmed incidents across all facilities per thousand visits.",
        "I exit if the rate exceeds 8 per thousand after every site reports.",
        "All sites have reported for the March quarter. We had 9 incidents over 1,000 visits.",
        [(2, "9"), (2, "1,000")], "8 per thousand", operator=">",
    )
    for reading in raw["measurement"]["readings"]:
        reading["period"] = "March quarter"
    raw["plan"] = dict(steps=[dict(operation="divide", inputs=["r1", "r2"])], outputs=["s1"])
    result, _ = await run(raw, ctx, operator=">", tests=[dict(period=period, expression="divide(f1,f2)")])
    assert bool(result.calculation) == valid
    if valid:
        assert result.calculation["results"] == ["9"]
        assert result.calculation["scale"] == 1_000

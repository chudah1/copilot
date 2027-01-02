"""A calculation must use source occurrences, not copied numbers or estimates."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services.calculation_rules import compile_rules
from app.services.verification import verify
from tests.test_hybrid_adversarial import annual_margin, kiln_sales, run
from tests.test_hybrid_sources import agreed
from tests.test_plan_reconstruction import formula
from tests.test_written_calculations import proposal


def pooled():
    raw, ctx = proposal(
        "I divide signups by all visits across both sites.",
        "I sell if the annual signup rate is below 25%.",
        "During the year the sites logged 520 visits and 480 visits respectively. "
        "There were 218 signups.",
        [(2, "218"), (1, "520 visits and 480 visits")], "25%",
    )
    raw["plan"] = formula("percentage r1 r2")
    return raw, ctx


def expression(text):
    return json.dumps(dict(intent="exit", scope_matches=True, tests=[dict(period="single", expression=text)]))


@pytest.mark.parametrize("audit,valid", [
    ("divide(f3,add(f2,f1))", True),
    ("divide(f3,subtract(f1,f2))", False),
    ("divide(f3,f1)", False),
    ("divide(f3,add(f1,f1))", False),
])
async def test_a_range_of_cited_operands_requires_two_source_readings(audit, valid):
    raw, ctx = pooled()
    reader = AsyncMock(side_effect=[expression("divide(f3,add(f1,f2))"), expression(audit)])
    result = await verify(raw, ctx, reader)
    assert [c.kwargs["name"] for c in reader.await_args_list] == ["semantic_extract", "semantic_audit"]
    for call in reader.await_args_list:
        report = json.loads(call.args[0])["report"]
        assert "[f1:520] visits and [f2:480] visits" in report["fact1"]
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["21.8"]
        assert [r["quantity"] for r in result.calculation["inputs"]] == ["520", "480", "218"]


@pytest.mark.parametrize("quote", ["520 visits and 481 visits", "20 visits and 480 visits", "1,000 visits"])
async def test_an_invented_total_cannot_request_a_rebuild(quote):
    raw, ctx = pooled()
    raw["measurement"]["readings"][1]["quantity"] = quote
    reader = AsyncMock()
    assert (await verify(raw, ctx, reader)).calculation is None
    reader.assert_not_awaited()


@pytest.mark.parametrize("notice", [
    "Those figures have been withdrawn.",
    "Correction: the combined number of visits was 750.",
])
async def test_a_grouped_citation_cannot_hide_a_later_correction(notice):
    raw, ctx = pooled()
    ctx["event"] += " " + notice
    reader = AsyncMock(return_value=expression("divide(f3,add(f1,f2))"))
    assert (await verify(raw, ctx, reader)).calculation is None
    reader.assert_not_awaited()


@pytest.mark.parametrize("swapped", [False, True])
async def test_grouped_expenses_must_use_sales_from_their_own_quarter(swapped):
    raw, ctx = proposal(
        "I track expense as a share of sales each quarter.",
        "I sell if this is above 60% for two consecutive quarters.",
        "In Q1 the expense items were $70 and $50 on sales of $150. "
        "In Q2 the expense items were $56 and $40 on sales of $170.",
        [(1, "$70 and $50"), (1, "$150"), (2, "$56 and $40"), (2, "$170")], "60%", operator=">",
    )
    raw["measurement"]["count"] = 2
    raw["plan"] = formula("percentage r1 r4", "percentage r3 r2")
    raw["plan"]["outputs"] = ["s1", "s2"]
    left, right = ("f6", "f3") if swapped else ("f3", "f6")
    reader = AsyncMock(return_value=json.dumps(dict(intent="exit", scope_matches=True, tests=[
        dict(period="Q1", expression=f"divide(add(f1,f2),{left})"),
        dict(period="Q2", expression=f"divide(add(f4,f5),{right})"),
    ])))
    # Only the first quarter breached. Swapping the sales figures would push both over 60%.
    assert (await verify(raw, ctx, reader)).calculation is None


@pytest.mark.parametrize("rebate,valid", [("€12", True), ("€15", False)])
async def test_reuse_of_exact_same_reading_has_one_receipt_entry(rebate, valid):
    raw, ctx = proposal(
        "I compare net receipts after rebates to total invoices.",
        "I sell when the retained fraction exceeds 85%.",
        f"Customers received {rebate} of rebates on €100 invoiced.",
        [(1, "€100"), (1, rebate), (1, "€100")], "85%", operator=">",
    )
    raw["plan"] = formula("subtract r1 r2", "percentage s1 r3")
    reply = json.loads(expression("divide(subtract(f2,f1),f2)"))
    reply.update(limit_id="c1", kind="level", operator=">")
    reader = AsyncMock(return_value=json.dumps(reply))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) is valid
    if valid:
        assert len(result.calculation["inputs"]) == 2


@pytest.mark.parametrize("old,new,quoted,valid", [
    ("$80", "$110 per tonne", "$80 per tonne", True),
    ("$80", "$110 a tonne", "$80", True),
    ("$80", "$110 a tonne", "$80 a tonne", True),
    ("$80", "$110 per tonne", "$80 per kg", False),
    ("$80 per kg", "$110 per tonne", "$80", False),
    ("€80", "$110 per tonne", "€80", False),
    ("$80", "$110", "$80 per tonne", False),
])
async def test_paired_prices_share_only_the_reported_denominator(old, new, quoted, valid):
    raw, ctx = proposal(
        "I divide recoveries by the price increase times the volume used.",
        "I sell if the recovery rate is below 80%.",
        f"The plant used 200 tonnes. The price went from {old} to {new}. Customers reimbursed $4,200.",
        [(1, "200 tonnes"), (2, quoted), (2, "$110"), (3, "$4,200")], "80%",
    )
    raw["plan"] = formula("subtract r3 r2", "multiply r1 s1", "percentage r4 s2")
    result = await agreed(raw, ctx, "divide(f4,multiply(f1,subtract(f3,f2)))")
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["70"]
        assert result.calculation["inputs"][1]["quantity"] == "$80"


@pytest.mark.parametrize("current,prior,valid", [
    ("31 August 2026", "31 August 2025", True),
    ("August 31, 2026", "31 Aug 2025", True),
    ("31 August 2025", "31 August 2026", False),
    ("31 August 2026", "31 August 2024", False),
    ("31 August 2026", "30 June 2025", False),
    ("31 June 2026", "31 June 2025", False),
])
async def test_dated_reports_must_refer_to_the_same_annual_cutoff(current, prior, valid):
    raw, ctx = annual_margin()
    ctx["event"] = ctx["event"].replace("This year", f"In the year ended {current}").replace(
        "Last year", f"In the year ended {prior}")
    result = await agreed(raw, ctx, ("divide(f3,f4)", "divide(f7,f8)"))
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["20"]


@pytest.mark.parametrize("cadence", ["quarter", "month"])
async def test_matching_annual_dates_cannot_prove_a_shorter_change(cadence):
    raw, ctx = annual_margin()
    why, definition, stop = ctx["conditions"]
    ctx["conditions"] = (why, definition.replace("annual ", ""),
                         stop.replace("year over year", f"{cadence} over {cadence}"))
    ctx["calculation_rules"] = compile_rules(ctx["conditions"])
    raw["measurement"]["cadence"] = cadence
    ctx["event"] = ctx["event"].replace("This year", "As of March 31, 2026,").replace(
        "Last year", "As of March 31, 2025,")
    result = await agreed(raw, ctx, ("divide(f3,f4)", "divide(f7,f8)"))
    assert result.calculation is None


async def test_blind_reader_sees_occurrences_in_context_and_not_the_proposal():
    raw, ctx = kiln_sales()
    result, reader = await run(raw, ctx)
    payload = json.loads(reader.await_args.args[0])
    assert "[f1:USD 92,000] of revenue before [f2:USD 10,000] in rebates" in payload["report"]["fact1"]
    assert "[f3:100] kilns" in payload["report"]["fact2"]
    assert "[c1:USD 840] per kiln" in payload["written"]["break1"]
    assert "inputs" not in payload and "plan" not in payload
    assert payload["periods"] == ["single"]
    assert all("[" not in r["quote"] for r in result.calculation["inputs"])


@pytest.mark.parametrize("factor,status,notice,valid", [
    ("three", "other", "", True), ("two", "other", "", False), ("three", "actual", "", False),
    ("three", "other", " Those figures have been withdrawn.", False),
    ("three", "other", " Correction: the actual refunds totalled £2.", False),
])
async def test_written_multiplier_is_a_definition_not_a_reported_amount(factor, status, notice, valid):
    raw, ctx = proposal(
        "For annual loss share multiply by three then divide refunds by charges.",
        "I sell if the annual loss share is above 12%.", "Annual refunds were £5 on charges of £100.",
        [(1, "£5"), (1, "£100"), (1, factor)], "12%", operator=">",
    )
    ctx["event"] += notice
    measure = raw["measurement"]
    measure.update(metric="annual loss share", cadence="year")
    for entry, metric in zip(measure["readings"], ["refunds", "charges", "multiply by three"], strict=True):
        entry["metric"] = metric
    measure["readings"][-1].update(fact_id="must1", status=status)
    raw["plan"] = formula("multiply r1 r3", "percentage s1 r2")
    reader = AsyncMock(return_value=json.dumps(dict(expression="divide(multiply(f1,c1),f2)", excluded=[], prior=[])))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["15"]
        assert [call.kwargs["name"] for call in reader.await_args_list] == ["calculation_compile", "calculation_audit"]
    else:
        reader.assert_not_awaited()


@pytest.mark.parametrize("basis,valid", [
    ("using the monthly rate multiplied by six months", True),
    ("over six months", False),
    ("for six months", False),
    ("over six weeks", False),
    ("for six stores", False),
    ("over the next six months", False),
    ("for six months of projected savings", False),
    ("for at least six months", False),
])
async def test_a_written_duration_may_cancel_a_rate_but_not_replace_a_fact(basis, valid):
    raw, ctx = proposal(
        f"I measure rent savings {basis} divided by the relocation cost.",
        "I sell if the savings ratio falls below 15%.",
        "Monthly rent fell from $900 a month to $800 a month. Relocation cost $5,000.",
        [(1, "$900"), (1, "$800"), (2, "$5,000")], "15%",
    )
    raw["measurement"]["readings"].append(
        dict(fact_id="must1", quantity="six", metric="duration", period="", status="other"))
    raw["plan"] = formula("subtract r1 r2", "multiply s1 r4", "percentage s2 r3")
    reader = AsyncMock(return_value=expression("divide(multiply(subtract(f1,f2),c1),f3)"))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["12"]
        assert result.calculation["inputs"][-1]["metric"] == "Written factor"


@pytest.mark.parametrize("prior,valid", [("October 2025", True), ("April 2025", False), ("October 2024", False)])
async def test_reporting_month_and_year_can_anchor_a_comparison(prior, valid):
    raw, ctx = annual_margin()
    ctx["event"] = ctx["event"].replace("This year", "At the end of October 2026").replace(
        "Last year", f"At the end of {prior}")
    answer = dict(intent="exit", scope_matches=True, limit_id="c1", operator=">", kind="decrease",
                  tests=[dict(period="current", expression="divide(f2,f3)"),
                         dict(period="prior", expression="divide(f5,f6)")])
    reader = AsyncMock(return_value=json.dumps(answer))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) is valid
    if valid:
        assert json.loads(reader.await_args.args[0])["periods"] == ["current", "prior"]


@pytest.mark.parametrize("alternative,valid", [
    ("add(multiply(f1,f3),multiply(f2,f3))", True),
    ("add(multiply(f1,f3),f2)", False),
])
async def test_equivalent_adjustments_are_matched_by_source_not_just_totals(alternative, valid):
    raw, ctx = proposal(
        "I compute the royalty by applying the contract rate to both domestic and export sales.",
        "I sell if royalties fall below $50.",
        "Domestic sales were $300 and export sales were $170. The royalty rate was 10%.",
        [(1, "$300"), (1, "$170"), (2, "10%")], "$50",
    )
    raw["plan"] = formula("add r1 r2", "multiply s1 r3")
    answer = json.loads(expression(alternative))
    reader = AsyncMock(return_value=json.dumps(answer | dict(limit_id="c1", kind="level", operator="<")))
    result = await verify(raw, ctx, reader)
    assert bool(result.calculation) is valid


@pytest.mark.parametrize("rate,operation,audit,valid", [
    ("15%", "percentage", "multiply(f3,subtract(f1,f2))", True),
    ("15%", "percentage", "divide(subtract(f1,f2),f3)", False),
    ("15%", "percentage", "multiply(f3,add(f1,f2))", False),
    ("15%", "divide", "multiply(f3,subtract(f1,f2))", False),
    ("0.15", "percentage", "multiply(f3,subtract(f1,f2))", False),
    ("115%", "percentage", "multiply(f3,subtract(f1,f2))", False),
])
async def test_applying_a_reported_rate_requires_an_independent_product(rate, operation, audit, valid):
    raw, ctx = proposal(
        "The fee is the contracted rate on billings after cancellations.",
        "I sell if the fee exceeds $100.",
        f"Billings totalled $900 with cancellations of $100. The contracted rate was {rate}.",
        [(1, "$900"), (1, "$100"), (2, rate)], "$100", operator=">",
    )
    raw["plan"] = formula("subtract r1 r2", f"{operation} r3 s1")
    result = await agreed(raw, ctx, audit)
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["120"]
        assert result.calculation["plan"]["steps"][-1]["operation"] == "multiply"


@pytest.mark.parametrize("unit,valid", [("kWh", True), ("Wh", False), ("kg", False)])
async def test_a_destination_is_not_a_unit_conversion(unit, valid):
    raw, ctx = proposal(
        "I track the share of generated power consumed on site, excluding exports.",
        "I sell if the consumption rate falls below 90%.",
        f"The plant generated 800 kWh. It sent 100 {unit} back to the utility.",
        [(1, "800"), (2, "100")], "90%",
    )
    raw["plan"] = formula("subtract r1 r2", "percentage s1 r1")
    result = await agreed(raw, ctx, "divide(subtract(f1,f2),f1)")
    assert bool(result.calculation) is valid
    if valid:
        assert result.calculation["results"] == ["87.5"]

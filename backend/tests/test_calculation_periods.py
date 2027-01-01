from decimal import Decimal

import pytest

from app.services.alert_measurements import Measurement, Reading
from app.services.calculation_engine import Plan, Step
from app.services.calculation_periods import source_periods
from app.services.plan_operands import bind_operands
from app.services.plan_predicate import Predicate


def periods(report, rows, formula, *, definition="Net fees for the quarter.", cadence="quarter",
            kind="level", unit="$", count=1):
    facts = {f"fact{i}": text for i, text in enumerate(report, 1)}
    readings = [Reading(fact_id=f"fact{i}", quantity=q, metric=m, period=p, status="actual")
                for i, q, m, p in rows]
    test = Measurement(condition_id="break1", metric="net fees", threshold="10", operator=">",
                       kind=kind, count=count, cadence=cadence, calculation="direct", readings=readings)
    rule = Predicate(definition, ">", Decimal(10), unit, "10", kind, cadence, count, definition)
    plan = Plan(steps=[Step(operation=op, inputs=args) for op, *args in (s.split() for s in formula)],
                outputs=[f"s{len(formula)}"])
    return source_periods(test, rule, bind_operands(test, facts), facts, plan)


def test_one_unambiguous_quarter_heading_can_cover_unlabelled_readings():
    rows = [(2, "$90", "Gross fees", ""), (2, "$20", "refunds", "Q3 2025")]
    assert periods(["Q3 2025 results.", "Gross fees were $90 and refunds were $20."],
                   rows, ["subtract r1 r2"]) == [2025 * 4 + 3] * 2


@pytest.mark.parametrize("heading", ["Final quarter-end report.", "Results for the quarter."])
def test_shared_quarter_anchor_needs_one_completed_reporting_period(heading):
    rows = [(2, "$90", "Gross fees", ""), (3, "$20", "Refunds", "")]
    report = [heading, "Gross fees were $90.", "Refunds were $20."]
    assert periods(report, rows, ["subtract r1 r2"]) == [None, None]
    for change in ["Results.", "Last quarter and this quarter.", "Q1 and Q2 results.", "Quarter and full-year results."]:
        with pytest.raises(ValueError):
            periods([change, *report[1:]], rows, ["subtract r1 r2"])
    with pytest.raises(ValueError):
        periods(report, rows, ["subtract r1 r2"], count=2)


def test_every_branch_of_a_pooled_margin_must_cover_the_written_half():
    report = ["Fourth quarter: sales were $80 and costs were $50.",
              "Sales were $30 and costs were $10 for the third quarter."]
    rows = [(1, "$80", "sales", "fourth quarter"), (1, "$50", "costs", ""),
            (2, "$30", "sales", "third quarter"), (2, "$10", "costs", "")]
    formula = ["add r1 r3", "add r2 r4", "subtract s1 s2", "percentage s3 s1"]
    options = dict(definition="Margin over the whole second half.", cadence="other", unit="%")
    assert periods(report, rows, formula, **options) == [None] * 4
    for quarter in ["second quarter", "fourth quarter", "third quarter last year"]:
        with pytest.raises(ValueError):
            periods([report[0], report[1].replace("third quarter", quarter)],
                    [(i, q, m, p.replace("third quarter", quarter)) for i, q, m, p in rows],
                    formula, **options)
    with pytest.raises(ValueError):
        periods(report, rows[:3], ["add r1 r3", "subtract s1 r2", "percentage s2 s1"], **options)
    with pytest.raises(ValueError):
        periods(report, rows, ["add r1 r2", "add r3 r4", *formula[2:]], **options)


@pytest.mark.parametrize("operation,unit", [("change", "%"), ("points", "points")])
def test_yoy_comparisons_require_current_then_prior_same_quarter_across_all_inputs(operation, unit):
    report = ["Q2 2025: fees were $25 and revenue was $50.",
              "Q2 2026: fees were $20 and revenue was $60."]
    rows = [(1, "$25", "fees", "Q2 2025"), (2, "$20", "fees", "Q2 2026"),
            (2, "$60", "revenue", "Q2 2026"), (1, "$50", "revenue", "Q2 2025")]
    formula = ["percentage r2 r3", "percentage r1 r4", f"{operation} s1 s2"]
    options = dict(kind="decrease", definition="Year-over-year fall in the fee rate.", unit=unit)
    assert periods(report, rows, formula, **options) == [0, 1, 1, 0]
    for wrong in [[*formula[:2], f"{operation} s2 s1"],
                  ["percentage r2 r4", "percentage r1 r3", formula[-1]]]:
        with pytest.raises(ValueError):
            periods(report, rows, wrong, **options)
    for label in ["Q1 2025", "Q2 2024", "Q2 2026"]:
        with pytest.raises(ValueError):
            periods([report[0].replace("Q2 2025", label), report[1]],
                    [(i, q, m, p.replace("Q2 2025", label)) for i, q, m, p in rows],
                    formula, **options)


def test_settled_population_must_match_the_case_and_all_adjustments_even_with_empty_labels():
    rows = [(2, "$90", "Fees", ""), (3, "$20", "Refunds", "spring cohort")]
    options = dict(definition="Pool fees less refunds across the spring cohort.", cadence="other")
    report = ["The spring cohort closed.", "Fees were $90.", "Refunds were $20 for the same cohort."]
    assert periods(report, rows, ["subtract r1 r2"], **options) == [None, None]
    for change in ["The summer cohort closed.", "The spring cohort is still open.", "The cohort closed."]:
        with pytest.raises(ValueError):
            periods([change, *report[1:]], rows, ["subtract r1 r2"], **options)
    with pytest.raises(ValueError):
        periods([*report[:2], "Refunds were $20 for the winter cohort."], rows, ["subtract r1 r2"], **options)


def test_full_year_aggregation_requires_two_halves_from_the_same_year_regardless_of_cadence_hint():
    rows = [(1, "$60", "Fees", ""), (2, "$30", "Fees", "")]
    options = dict(definition="Net fees across the full fiscal year.", cadence="other")
    first = "Fees in the first half of 2025 were $60."
    assert periods([first, "Fees in the second half of 2025 were $30."],
                   rows, ["add r1 r2"], **options) == [2025, 2025]
    for date in ["second half of 2024", "first half of 2025", "Q3 2025"]:
        with pytest.raises(ValueError):
            periods([first, f"Fees in {date} were $30."], rows, ["add r1 r2"], **options)


def test_year_ago_comparator_in_same_fact_is_bound_by_source_span_not_global_heading():
    report = ["Q3 fees were $80 against $90 a year earlier.",
              "There were 20 clients in the quarter.", "Last year's third quarter had 18 clients."]
    rows = [(1, "$90", "$90", "a year earlier"), (1, "$80", "fees", "Q3"),
            (2, "20", "clients", "the quarter"), (3, "18", "clients", "last year's third quarter")]
    formula = ["divide r1 r4", "divide r2 r3", "change s2 s1"]
    options = dict(definition="Year-over-year drop in quarterly fees per client.", kind="decrease", unit="%")
    assert periods(report, rows, formula, **options) == [0, 1, 1, 0]
    for wrong in ["the previous quarter", "another quarter", "Q1", "the month"]:
        with pytest.raises(ValueError):
            periods([report[0], report[1].replace("the quarter", wrong), report[2]],
                    [*rows[:2], (2, "20", "clients", wrong), rows[3]], formula, **options)
    with pytest.raises(ValueError):
        periods(report, [(1, "$90", "$90", "Q3"), *rows[1:]], formula, **options)


def test_a_pooled_population_needs_disjoint_groups_maturing_over_the_same_window():
    report = ["The update covers two cohorts.", "The older one had 60 members at day 30.",
              "It had 42 renewals.", "The newer cohort had 80 members.",
              "There were 55 renewals in the 30-day window.", "The groups do not overlap."]
    rows = [(4, "80", "members", ""), (2, "60", "members", ""),
            (5, "55", "renewals", ""), (3, "42", "renewals", "")]
    options = dict(definition="Pool the two latest cohorts to measure renewals within 30 days.",
                   cadence="other", unit="%")
    formula = ["add r1 r2", "add r3 r4", "percentage s2 s1"]
    assert periods(report, rows, formula, **options) == [None] * 4
    for index, change in [(0, "The update covers three cohorts."), (1, "The older one had 60 members at day 60."),
                          (4, "There were 55 renewals."), (5, "The groups overlap.")]:
        with pytest.raises(ValueError):
            periods([*report[:index], change, *report[index + 1:]], rows, formula, **options)
    with pytest.raises(ValueError):
        periods(report, rows, ["add r1 r3", "add r2 r4", "percentage s2 s1"], **options)


def test_latest_pair_needs_an_explicit_aggregate_and_proof_of_consecutive_quarters():
    report = ["The report presents consecutive quarterly figures.",
              "The earlier quarter saw $65 in fees.", "Refunds were $12.",
              "The latest quarter saw $70 in fees and $15 in refunds."]
    rows = [(2, "$65", "fees", "earlier quarter"), (3, "$12", "refunds", ""),
            (4, "$70", "fees", "latest quarter"), (4, "$15", "refunds", "latest quarter")]
    formula = ["subtract r1 r2", "subtract r3 r4", "add s1 s2"]
    definition = "Pool the two most recent quarters to measure net fees."
    assert periods(report, rows, formula, definition=definition) == [None] * 4
    with pytest.raises(ValueError):
        periods(report[1:], [(i - 1, q, m, p) for i, q, m, p in rows], formula, definition=definition)
    with pytest.raises(ValueError):
        periods(report, rows, formula, definition="Two consecutive quarterly misses.")
    with pytest.raises(ValueError):
        periods(report, [rows[0], (3, "$12", "refunds", "latest quarter"), *rows[2:]], formula,
                definition=definition)


def test_prior_year_heading_alone_does_not_establish_the_current_quarter():
    report = ["Fees were $80 for the quarter.", "Fees were $90 in last year's Q3."]
    rows = [(1, "$80", "fees", "the quarter"), (2, "$90", "fees", "last year's Q3")]
    with pytest.raises(ValueError):
        periods(report, rows, ["change r1 r2"], definition="Year-over-year change in quarterly fees.",
                unit="%", kind="decrease")


def test_dated_figures_must_still_share_a_single_population():
    report = ["Q3 fees for the spring cohort were $80.", "Refunds for the winter cohort were $10."]
    rows = [(1, "$80", "fees", "Q3"), (2, "$10", "refunds", "Q3")]
    with pytest.raises(ValueError):
        periods(report, rows, ["subtract r1 r2"], definition="Quarterly net fees for the spring cohort.")


def test_counted_remainder_is_not_a_new_period_but_a_competing_window_is():
    report = ["The final figures cover a 91-day quarter.",
              "Four sites earned $90.", "The other six earned $20."]
    rows = [(2, "$90", "earned", ""), (3, "$20", "earned", "")]
    assert periods(report, rows, ["add r1 r2"]) == [None, None]
    for change in ["The other six months earned $20.", "The other six earned $20 last quarter.",
                   "The other six earned $20 in a 90-day quarter.", "The other quarter earned $20."]:
        with pytest.raises(ValueError):
            periods([*report[:2], change], rows, ["add r1 r2"])


@pytest.mark.parametrize("heading", [
    "For the quarter ended in 2025", "For the month ended in 2025", "Interim results in 2025",
    "Year-to-date in 2025", "During 2025", "Fiscal year to date", "Annual report: first quarter",
])
def test_a_calendar_year_or_incomplete_period_does_not_establish_full_year_coverage(heading):
    with pytest.raises(ValueError):
        periods([f"{heading}: fees were $60 and refunds were $20."],
                [(1, "$60", "fees", ""), (1, "$20", "refunds", "")], ["subtract r1 r2"],
                definition="Full-year net fees.", cadence="year")


@pytest.mark.parametrize("heading,definition,cadence", [
    ("Q1", "Net fees for Q2.", "quarter"),
    ("Q2 2024", "Net fees in Q2 2025.", "quarter"),
    ("March", "Net fees in April.", "month"),
    ("Full-year figures", "Quarterly net fees.", "year"),
    ("The quarter", "Monthly net fees.", "quarter"),
    ("Q2", "Net fees over the two most recent quarters.", "quarter"),
    ("Final Q3", "Two-quarter net fees.", "quarter"),
    ("The quarter", "Net fees across the second half.", "quarter"),
    ("Annual results", "Second-half net fees.", "year"),
    ("Results for the quarter to date", "Quarterly net fees.", "quarter"),
    ("First month of the quarter", "Quarterly net fees.", "quarter"),
])
def test_a_single_report_must_match_the_written_period_not_just_the_proposed_cadence(heading, definition, cadence):
    with pytest.raises(ValueError):
        periods([f"{heading}: fees were $60 and refunds were $20."],
                [(1, "$60", "fees", ""), (1, "$20", "refunds", "")], ["subtract r1 r2"],
                definition=definition, cadence=cadence)


def test_month_weights_within_one_fiscal_year_are_not_independent_reporting_windows():
    report = ["The final fiscal-year statement lists a balance of $160 for the first three months "
              "and $240 for the remaining nine."]
    rows = [(1, "$160", "balance", "first three months"), (1, "three", "months", "first three months"),
            (1, "$240", "$240", "remaining nine"), (1, "nine", "remaining", "remaining nine")]
    formula = ["multiply r1 r2", "multiply r3 r4", "add s1 s2", "add r2 r4", "divide s3 s4"]
    assert periods(report, rows, formula, definition="Annual average balance weighted by months outstanding.",
                   cadence="year") == [None] * 4

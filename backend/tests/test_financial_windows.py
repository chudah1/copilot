from decimal import Decimal
from fractions import Fraction

import pytest

from app.services.alert_measurements import Measurement, Reading
from app.services.calculation_engine import Plan, Step
from app.services.financial_windows import table_periods
from app.services.plan_operands import Operand
from app.services.plan_predicate import Predicate


def window(labels=("FY 2024", "H1 2024", "H1 2025"), *,
           definition="Rental receipts less repairs as a share of rental receipts over the latest twelve months.",
           columns=("rental receipts", "repair costs"), steps=None, cadence="other"):
    facts = {"fact1": "Figures in millions of pounds, in order: " + ", ".join(columns)}
    rows, operands = [], []
    for i, label in enumerate(labels, 2):
        key = f"fact{i}"
        text = facts[key] = f"{label}: {10*i}, {i}."
        for metric, amount in zip(columns, (10*i, i), strict=True):
            quote = str(amount)
            start = text.index(quote, text.index(":"))
            rows.append(Reading(fact_id=key, quantity=quote, metric=metric, period=label, status="actual"))
            operands.append(Operand(Fraction(amount * 10**6), "£", text, start, start + len(quote)))
    test = Measurement(condition_id="break1", metric="margin", threshold="95%", operator="<",
                       kind="level", cadence=cadence, count=1, calculation="ratio", readings=rows)
    rule = Predicate("I exit below 95%.", "<", Decimal(95), "%", "95%", "level", cadence, 1, definition)
    steps = steps or ["subtract r1 r3", "add s1 r5", "subtract r2 r4", "add s3 r6",
                      "subtract s2 s4", "percentage s5 s2"]
    plan = Plan(steps=[Step(operation=op, inputs=refs) for op, *refs in (s.split() for s in steps)],
                outputs=[f"s{len(steps)}"])
    return table_periods(test, rule, operands, facts, plan)


@pytest.mark.parametrize("labels,year", [
    (("FY 2024", "H1 2024", "H1 2025"), 2025),
    (("Full year 2022", "First six months of 2022", "First half of 2023"), 2023),
    (("Calendar year 2020", "Q1 2020", "Q1 2021"), 2021),
    (("Previous full fiscal year", "First half of the same year", "First half of this fiscal year"), None),
    (("Last fiscal year", "First nine months of that year", "First nine months of the new year"), None),
    (("FY2023", "H1 FY2023", "H1 FY2024"), 2024),
])
def test_rolling_flows_require_matched_interims_and_retain_source_order(labels, year):
    assert window(labels) == [year] * 6
    # Move the newest period first; net deductions within each row before
    # bridging, and calculate the denominator separately.
    steps = ["subtract r1 r2", "subtract r3 r4", "subtract r5 r6", "add s1 s2", "subtract s4 s3",
             "add r3 r1", "subtract s6 r5", "percentage s5 s7"]
    assert window((labels[2], *labels[:2]), steps=steps) == [year] * 6


@pytest.mark.parametrize("labels", [
    ("FY 2024", "H1 2024", "H2 2025"), ("FY 2024", "H1 2024", "H1 2026"),
    ("FY 2024", "H1 2024", "Q1 2025"), ("FY 2024", "H1 2024", "H1 2024"),
    ("FY 2024", "H1 2024", "First half of this year"), ("FY 2024", "Q2 2024", "Q2 2025"),
    ("FY 2024", "H1 CY 2024", "H1 FY 2025"), ("FY 2023", "H1 2024", "H1 2025"),
    ("FY 2024", "H1 2024", "H1 2025 preliminary"),
    ("Prior fiscal year", "First half of the previous year", "First half of next fiscal year"),
    ("Last fiscal year", "First half of that year", "First half of current"),
    ("That year", "First half of last year", "First half of this year"),
    ("Last fiscal year", "First half of this fiscal year", "First half of that same year"),
])
def test_no_incomplete_stale_or_mixed_windows(labels):
    with pytest.raises(ValueError):
        window(labels)


@pytest.mark.parametrize("first,second", [
    ("subtract r1 r4", "subtract r2 r3"),  # swap the two metric columns
    ("subtract r1 r5", "subtract r2 r6"),  # subtract the wrong interim
    ("add r1 r3", "add r2 r4"),           # count overlapping periods
])
def test_periods_must_cancel_within_each_column_not_across_the_whole_plan(first, second):
    last = ("r3", "r4") if "r5" in first else ("r5", "r6")
    with pytest.raises(ValueError):
        window(steps=[first, f"add s1 {last[0]}", second, f"add s3 {last[1]}", "percentage s2 s4"])


@pytest.mark.parametrize("label", ["inventory balance", "cash on hand", "average costs", "earnings per share",
                                   "cash", "market value", "change in earnings per share"])
def test_point_in_time_or_nonadditive_columns_are_not_flows(label):
    with pytest.raises(ValueError):
        window(columns=("sales", label))


@pytest.mark.parametrize("definition", [
    "Latest twelve months at each Q1 close.", "Trailing year at each year-end.",
    "First nine months divided by the last four quarters.", "Latest twelve months at the September report.",
    "Not the latest twelve months.", "Trailing year less the last six months.",
    "Use last year.", "Trailing twelve months as of the second half.",
    "Use the latest year.", "Only compare the last year at a half-year report.",
])
def test_the_written_test_must_authorize_the_report_date_and_only_one_window(definition):
    with pytest.raises(ValueError):
        window(definition=definition)


def test_half_year_measure_needs_half_year_data_not_an_arbitrary_matched_pair():
    definition = "Use the latest twelve months at each half-year report."
    assert window(definition=definition) == [2025] * 6
    with pytest.raises(ValueError):
        window(("FY 2024", "Q1 2024", "Q1 2025"), definition=definition)


def test_single_quarter_table_does_not_satisfy_a_rolling_rule():
    assert window(("Q3 2024",), definition="Quarterly margin.", cadence="quarter",
                  steps=["subtract r1 r2", "percentage s1 r1"]) == [2024 * 4 + 3] * 2
    with pytest.raises(ValueError):
        window(("Q3 2024",), steps=["subtract r1 r2", "percentage s1 r1"])
    with pytest.raises(ValueError):
        window(definition="Use the latest nine months.")

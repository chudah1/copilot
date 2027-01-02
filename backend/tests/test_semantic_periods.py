import pytest

from app.services.calculation_engine import Plan, Step
from app.services.calculation_rules import compiled_exit
from app.services.figure_catalog import figures
from app.services.semantic_periods import required_periods, verify_comparison


QUARTERS = "Two quarters in a row below €20m apiece and I sell."
HALVES = "Two successive fiscal halves under 78% and I exit."


@pytest.mark.parametrize("stop", [
    "I sell below 80%.", "I sell if the payback exceeds 36 months.",
    "Over 2 years of runway is my limit.", "I sell above 10% of running costs.",
    "I sell below 2 quarters of runway.", "I sell below 5% retention after 12 months.",
    "One full fiscal year under 50% and I sell.",
])
def test_one_result_needs_no_calendar(stop):
    assert required_periods(stop, 1, "") == ()


def test_shared_half_heading_identifies_a_pair_of_results():
    event = ("Separate figures for the first and second halves, in millions. "
             "Capacity was 12 and 13; usage was 7 and 8 respectively.")
    assert required_periods(HALVES, 2, event) == ("first half", "second half")


@pytest.mark.parametrize("event, labels", [
    ("Balances at the preceding 31 December, 31 March and 30 June respectively: 8, 9, 11.",
     ("31 March", "30 June")),
    ("As at 31 Dec, 31 Mar, 30 Jun: 8, 9, 11.", ("31 Mar", "30 Jun")),
    ("Quarterly levels: September 30, December 31: 9, 11.", ("September 30", "December 31")),
    ("Q1 2026: 11; Q4 2025: 9.", ("Q4 2025", "Q1 2026")),
])
def test_quarter_ends_are_chronological_and_drop_the_opening_balance(event, labels):
    assert required_periods(QUARTERS, 2, event) == labels


def test_count_and_comparison_do_not_conflict():
    assert required_periods("Over 10% in 3 consecutive quarters and I sell.", 3,
                            "Q2: 10, Q3: 14, Q4: 17.") == ("Q2", "Q3", "Q4")


@pytest.mark.parametrize("stop,count", [
    (HALVES, 1), (QUARTERS, 1), (QUARTERS, 3), ("I exit below 45%.", 2),
    ("I exit below 45% for two quarters.", 2), ("Below 20 for 2 successive months.", 2),
    ("Combined sales under 40 for two consecutive quarters.", 2),
    ("Two adjacent reported quarters total less than 40.", 2),
    ("I sell if the average over two consecutive quarters dips below 20.", 2),
    ("I sell below 15 for two quarters in a row or three consecutive quarters below 20.", 2),
    ("Below 20 for five consecutive quarters.", 5),
    ("I sell below 10% for two half-years.", 1),
    ("I sell below 10% after two bad quarters.", 1),
])
def test_count_must_match_a_single_supported_run(stop, count):
    with pytest.raises(ValueError):
        required_periods(stop, count, "Q1: 4, Q2: 6, Q3: 7.")


@pytest.mark.parametrize("event", [
    "A single quarter with sales of 12.", "Q1: 12, Q1: 9.", "Q1: 12, Q3: 9.",
    "Q4 2024: 8, Q1 2026: 9.", "Q1 2026: 8, Q2: 9.",
    "30 March and 30 June: 12, 9.", "31 March and 31 July: 12, 9.",
    "Q1: 12, Q2 expected to be 9.",
    "Q1 and Q2 combined generated 70 and 80 in the two regions.",
])
def test_ambiguous_or_incomplete_quarters_do_not_count(event):
    with pytest.raises(ValueError):
        required_periods(QUARTERS, 2, event)


@pytest.mark.parametrize("event", [
    "The first half showed 7 and 8.", "Across both halves combined sales were 10.",
    "The first and second halves together generated 10.",
    "The combined sales and costs for the first and second halves were 10 and 8.",
    "We forecast 3 and 4 for the first and second halves.",
])
def test_unclear_or_combined_halves_do_not_count(event):
    with pytest.raises(ValueError):
        required_periods(HALVES, 2, event)


@pytest.mark.parametrize("measure,comparison,report", [
    ("annual", "year on year", "Quarterly yield fell from 24% to 20% between Q1 and Q2."),
    ("annual", "year on year", "Annual yield fell from 24% to 20% over three years."),
    ("quarterly", "from the prior quarter", "Annual yield fell from 24% to 20% over the last year."),
    ("quarterly", "from the prior quarter", "Yield fell from 24% to 20% between Q1 and Q3."),
    ("quarterly", "from the prior quarter", "Yield fell from 24% to 20% between Q1 and Q4."),
    ("quarterly", "from the prior quarter", "Monthly yield fell from 24% to 20% this month."),
    ("annual", "year on year", "Annual yield fell from 24% to 20% between 2023 and 2026."),
    ("quarterly", "year on year", "Yield fell from 24% to 20% between Q1 and Q2."),
])
def test_matching_source_order_does_not_prove_the_written_comparison_period(measure, comparison, report):
    rule = compiled_exit(dict(conditions=("", f"Track {measure} yield.",
        f"I sell if yield falls by more than 3 percentage points {comparison}.")))
    plan = Plan(steps=[Step(operation="points", inputs=["f2", "f1"])], outputs=["s1"])
    facts = {"fact1": report}
    with pytest.raises(ValueError):
        verify_comparison(plan, figures(facts, "f"), facts, rule)


def test_same_quarter_last_year_is_an_annual_comparison_of_quarterly_results():
    rule = compiled_exit(dict(conditions=("", "Track quarterly yield.",
        "I sell if yield falls by more than 3 percentage points year on year.")))
    facts = {"fact1": "Quarterly yield fell from 24% to 20% year on year."}
    plan = Plan(steps=[Step(operation="points", inputs=["f2", "f1"])], outputs=["s1"])
    verify_comparison(plan, figures(facts, "f"), facts, rule)


@pytest.mark.parametrize("cadence,report,current,prior", [
    ("annual", "Revenue was £12 in 2022 and £16 in 2023.", "f3", "f1"),
    ("annual", "Revenue was £12 in 2023 and £16 in 2022.", "f1", "f3"),
    ("annual", "In 2022 we took £12. In 2023 we took £16.", "f4", "f2"),
    ("annual", "We shipped 12 units last year and 16 units this year.", "f2", "f1"),
    ("annual", "This year we shipped 12 units, versus 16 units last year.", "f1", "f2"),
    ("quarterly", "In the June quarter last year we shipped 12 units. This June quarter we shipped 16.",
     "f2", "f1"),
    ("quarterly", "Our March quarter sales were 16. Last March quarter sales were 12.", "f1", "f2"),
    ("quarterly", "Last September quarter sales were 12. The Sep quarter sales were 16.", "f2", "f1"),
])
def test_dated_levels_are_bound_locally_in_either_order(cadence, report, current, prior):
    from app.services.calculation_rules import references

    rule = compiled_exit(dict(conditions=("", f"Track {cadence} sales.",
        "I sell if sales decrease by more than 3% year on year.")))
    facts = references(fact=report)
    catalog = figures(facts, "f")
    plan = Plan(steps=[Step(operation="change", inputs=[current, prior])], outputs=["s1"])
    verify_comparison(plan, catalog, facts, rule)
    plan.steps[0].inputs.reverse()
    with pytest.raises(ValueError):
        verify_comparison(plan, catalog, facts, rule)


@pytest.mark.parametrize("report,current,prior", [
    ("In 2023 and 2024, we sold 16 and 12 units.", "f3", "f4"),
    ("In the March quarter last year we sold 12. This June quarter we sold 16.", "f2", "f1"),
    ("Sales were 12 in 2023 and 16 in 2024.", "f4", "f2"),
    ("We sold 12 and 16 units in 2024.", "f2", "f1"),
    ("June quarter sales were 12. March quarter sales were 16.", "f2", "f1"),
    ("June quarter sales were 12. June quarter sales were 16.", "f2", "f1"),
    ("Last June quarter sales were 12. Last June quarter sales were 16.", "f2", "f1"),
    ("June quarter sales were 12. Last March quarter sales were 16.", "f1", "f2"),
    ("June quarter sales were 12. Last June quarter sales were 16. June quarter sales were 19.", "f1", "f2"),
    ("June quarter sales were 12 in 2023. Last June quarter sales were 16.", "f1", "f3"),
    ("Next June quarter sales were 12. Last June quarter sales were 16.", "f1", "f2"),
])
def test_calendar_metadata_and_ambiguous_labels_are_not_levels(report, current, prior):
    from app.services.calculation_rules import references

    rule = compiled_exit(dict(conditions=("", "Track quarterly sales.",
        "I sell if sales decrease by more than 3% year on year.")))
    facts = references(fact=report)
    plan = Plan(steps=[Step(operation="change", inputs=[current, prior])], outputs=["s1"])
    with pytest.raises(ValueError):
        verify_comparison(plan, figures(facts, "f"), facts, rule)

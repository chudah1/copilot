from dataclasses import replace
from decimal import Decimal

import pytest

from app.services.alert_measurements import Reading
from app.services.plan_predicate import Predicate
from app.services.plan_windows import comparison_periods


WINDOW = Predicate("Exit on a rise above 40 bps.", ">", Decimal(".4"), "points", "40 bps",
                   "increase", "other", 1, "Compare six weeks after launch to the six weeks before.")
QUARTER = replace(WINDOW, cadence="quarter", text="Compare the share with the same quarter a year ago.")


def rows(index, label):
    return [Reading(fact_id=f"fact{index}", metric="units", quantity=q, period=label, status="actual")
            for q in ("8", "75")]


def test_windows_are_derived_from_evidence_not_reading_or_publication_order():
    current, prior = "first 6 weeks under the new policy", "six weeks before launch"
    facts = {"fact2": f"In the {prior}, 8 of 75 units were returned.",
             "fact1": f"In the {current}, 8 of 75 units were returned."}
    old, new = rows(2, prior), rows(1, current)
    assert comparison_periods(WINDOW, [old[0], *new, old[1]], facts) == [0, 1, 1, 0]


@pytest.mark.parametrize("prior,current", [
    ("six weeks before", "six weeks following the launch"),
    ("six weeks before launch", "six weeks after"),
    ("six weeks before the rules changed", "first six weeks under the new rules"),
])
def test_omitted_or_relative_anchor_is_not_a_conflicting_named_event(prior, current):
    facts = {"fact1": f"In the {prior}, 8 of 75 units.", "fact2": f"In the {current}, 8 of 75 units."}
    assert comparison_periods(WINDOW, rows(1, prior) + rows(2, current), facts) == [0, 0, 1, 1]


@pytest.mark.parametrize("prior,current", [
    ("launch", "Christmas"),
    ("Christmas", "Christmas"),
    ("launch", "launch in a different region"),
])
def test_abbreviated_citations_cannot_hide_a_different_event_or_scope(prior, current):
    facts = {"fact1": f"Six weeks before {prior}: 8 of 75 units.",
             "fact2": f"Six weeks after {current}: 8 of 75 units."}
    with pytest.raises(ValueError):
        comparison_periods(WINDOW, rows(1, "six weeks before") + rows(2, "six weeks after"), facts)


@pytest.mark.parametrize("old,new", [
    ("six weeks before", "four weeks after"),
    ("six weeks before", "six days after"),
    ("two weeks before", "two weeks after"),
    ("six weeks before", "six weeks before"),
    ("six weeks before", "six weeks"),
    ("six weeks before", "six weeks after in 2024"),
    ("six weeks before", "six weeks after or nine weeks after"),
    ("six weeks before", "six weeks after (forecast)"),
    ("six weeks before", "six weeks after and before"),
    ("six weeks before", "six weeks after last season"),
    ("six weeks before", "six weeks after (FY24)"),
    ("six weeks before", "six weeks after but not yet final"),
    ("six weeks before", "week 6 after"),
    ("six weeks before", "2.6 weeks after"),
    ("six weeks before", "3 to 6 weeks after"),
    ("six weeks before", "3-6 weeks after"),
    ("six weeks before", "1/6 weeks after"),
    ("six weeks before", "-6 weeks after"),
    ("six weeks before Christmas", "first six weeks under the new plan"),
])
def test_equal_source_durations_and_written_window_required(old, new):
    facts = {"fact1": f"{old}: 8 of 75 units.", "fact2": f"{new}: 8 of 75 units."}
    with pytest.raises(ValueError):
        comparison_periods(WINDOW, rows(1, old) + rows(2, new), facts)


def test_only_cited_labels_can_be_inherited_from_an_unambiguous_reporting_heading():
    facts = {"fact1": "Final second-quarter inspection results.",
             "fact2": "A total of 8 out of 75 units failed.",
             "fact3": "The inspectors counted 2 units twice.",
             "fact4": "In the previous year's second quarter, 8 out of 75 units failed."}
    overlap = rows(3, "second-quarter")[0].model_copy(update={"quantity": "2"})
    readings = [overlap, *rows(4, "previous year's second quarter"), *rows(2, "second-quarter")]
    assert comparison_periods(QUARTER, readings, facts) == [1, 0, 0, 1, 1]
    for fact, change in [("fact1", "Preliminary Q2 report."), ("fact1", "Final third-quarter results."),
                         ("fact2", "Q3: 8 out of 75 units failed."), ("fact3", "Last month, 2 failed twice.")]:
        with pytest.raises(ValueError):
            comparison_periods(QUARTER, readings, {**facts, fact: change})


@pytest.mark.parametrize("a,b,expected", [
    ("Q3 2024", "Q3 2025", [0, 0, 1, 1]),
    ("Q2 2026", "Q2 2025", [1, 1, 0, 0]),
    ("Q3 2024", "Q4 2025", None),
    ("Q3 2022", "Q3 2025", None),
    ("Q3 2024", "Q3", None),
    ("Q3", "Q3", None),
    ("Q3", "Q3 last year and Q4", None),
    ("Q3 2024 and 2023", "Q3 2025", None),
    ("Q3 last year", "Q3 2025", None),
    ("previous Q3", "Q3 last year", None),
    ("Q3", "Q3 last year and a prior fiscal period", None),
])
def test_annual_comparison_requires_paired_quarters_and_a_written_request(a, b, expected):
    facts = {"fact1": f"{a}: 8 of 75 units.", "fact2": f"{b}: 8 of 75 units."}
    readings = rows(1, a) + rows(2, b)
    if expected:
        assert comparison_periods(QUARTER, readings, facts) == expected
    else:
        with pytest.raises(ValueError):
            comparison_periods(QUARTER, readings, facts)
    with pytest.raises(ValueError):
        comparison_periods(replace(QUARTER, text="Compare the previous quarter."), readings, facts)


def test_wrong_named_quarter_and_nonactual_or_uncited_labels_cannot_establish_comparison():
    facts = {"fact1": "Q3 2025: 8 of 75 units.", "fact2": "Q3 2026: 8 of 75 units."}
    readings = rows(1, "Q3 2025") + rows(2, "Q3 2026")
    with pytest.raises(ValueError):
        comparison_periods(replace(QUARTER, text="Compare Q2 with the same quarter last year."), readings, facts)
    for field in ({"period": "Q2 2025"}, {"period": ""}, {"status": "forecast"}, {"fact_id": "fact9"}):
        with pytest.raises(ValueError):
            comparison_periods(QUARTER, [readings[0].model_copy(update=field), *readings[1:]], facts)

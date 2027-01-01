"""Only the cited row of a single dated series may supply each plan operand."""
import pytest

from app.services.alert_measurements import extract_measurement
from app.services.calculation_engine import Plan, Step
from app.services.calculation_grounding import verify_plan


def _rolling(source, pairs, *, date_labels=False):
    facts = {"fact1": source}
    conditions = {"break1": "I exit if operating income totals less than $20 million over two consecutive quarters."}
    measurement = dict(
        condition_id="break1", metric="operating income", threshold="$20 million", operator="<",
        kind="level", cadence="quarter", count=2, calculation="sum",
        readings=[dict(fact_id="fact1", period=p, metric=p if date_labels else ("operating income" if not i else ""),
                       quantity=v, status="actual") for i, (p, v) in enumerate(pairs)],
    )
    extracted = extract_measurement(measurement, conditions=conditions, facts=facts)
    plan = Plan(steps=[Step(operation="rolling_sum", inputs=["r1", "r2"])], outputs=["s1"])
    return verify_plan(plan, extracted, conditions=conditions, facts=facts)


@pytest.mark.parametrize("first,second,sep", [
    ("Q4 2025", "Q1 2026", "; "),
    ("December 2025", "March 2026", ", "),
    ("quarter ended December 31, 2025", "quarter ended March 31, 2026", "; "),
])
def test_shared_heading_only_applies_to_matching_dated_cells(first, second, sep):
    source = ("The Q1 2026 filing lists operating income in millions of dollars: "
              f"Q3 2025, +90{sep}{first}, +24{sep}{second}, -7.")
    receipt = _rolling(source, [(second, "-7"), (first, "+24")])
    assert receipt["results"] == ["17000000"]
    assert [i["quote"] for i in receipt["inputs"]] == [source, source]


def test_quarter_labels_can_recover_the_cited_single_metric_from_the_header():
    table = ("The interim report lists quarterly operating income in millions of dollars: "
             "Q4 2025, +35; Q1 2026, -4; Q2 2026, +11.")
    receipt = _rolling(table, [("Q2 2026", "+11"), ("Q1 2026", "-4")], date_labels=True)
    assert receipt["results"] == ["7000000"]
    assert [item["metric"] for item in receipt["inputs"]] == ["quarterly operating income"] * 2


@pytest.mark.parametrize("date_labels", [True, False])
def test_cannot_select_a_stale_rolling_window_even_if_it_breaches(date_labels):
    table = ("Operating income in millions of dollars: "
             "Q3 2026, +47; Q1 2026, -4; Q2 2026, +11.")
    with pytest.raises(ValueError):
        _rolling(table, [("Q2 2026", "+11"), ("Q1 2026", "-4")], date_labels=date_labels)


@pytest.mark.parametrize("heading", [
    "Net income", "Adjusted operating income", "Operating income and sales",
    "Cumulative operating income", "Forecast operating income", "Operating income in thousands of euros",
])
def test_dates_cannot_stand_in_for_wrong_or_ambiguous_header(heading):
    if " in " not in heading:
        heading += " in millions of dollars"
    with pytest.raises(ValueError):
        _rolling(heading + ": Q1 2026, -4; Q2 2026, +11.",
                 [("Q1 2026", "-4"), ("Q2 2026", "+11")], date_labels=True)


def test_conflicting_unselected_cell_scale_and_dates_are_ambiguous():
    for previous in ["Q4 2025, £25", "Q4, $25", "quarter ended December 38, 2025, $25"]:
        with pytest.raises(ValueError):
            _rolling(f"Operating income: {previous}; Q1 2026, $4; Q2 2026, $11.",
                     [("Q1 2026", "$4"), ("Q2 2026", "$11")], date_labels=True)


@pytest.mark.parametrize("heading,valid", [
    ("Cash from operating activities", True),
    ("Cash from financing activities", False),
    ("Cash", False),
])
def test_rolling_reference_requires_the_whole_metric_in_the_linked_condition(heading, valid):
    conditions = {"must1": "I need $40 million in cash from operations over the latest two quarters combined.",
                  "break1": "I exit when that rolling two-quarter sum falls below $40 million."}
    facts = {"fact1": f"{heading} in millions of dollars: Q2 2026, +29; Q3 2026, -7."}
    measurement = dict(condition_id="break1", metric="rolling two-quarter sum",
                       threshold="$40 million", operator="<", kind="level", cadence="quarter",
                       count=2, calculation="sum",
                       readings=[dict(fact_id="fact1", metric=p, period=p, quantity=q, status="actual")
                                 for p, q in [("Q2 2026", "+29"), ("Q3 2026", "-7")]])
    plan = Plan(steps=[Step(operation="rolling_sum", inputs=["r1", "r2"])], outputs=["s1"])
    if valid:
        receipt = verify_plan(plan, measurement, conditions=conditions, facts=facts)
        assert receipt["results"] == ["22000000"]
        assert receipt["inputs"][0]["metric"] == heading
    else:
        with pytest.raises(ValueError):
            verify_plan(plan, measurement, conditions=conditions, facts=facts)


@pytest.mark.parametrize("rows,pairs", [
    ("Q1, +24, Q2, -7", [("Q1", "-7"), ("Q2", "+24")]),
    ("Q1, +24; Q2, -7", [("Q1", "24"), ("Q2", "-7")]),
    ("Q1, +24; Q2, -7", [("Q1", "+24"), ("Q2", "7")]),
    ("Q1, +24; Q2, -7", [("Q2", "-7"), ("Q2", "-7")]),
    ("Q1, +24; Q2, -7; Q2, -8", [("Q1", "+24"), ("Q2", "-7")]),
    ("Q1, +24; Q2, -7 projected", [("Q1", "+24"), ("Q2", "-7")]),
    ("Q1, +24; Q2, financing income -7", [("Q1", "+24"), ("Q2", "-7")]),
    ("Q1, +24; Q2, $7", [("Q1", "+24"), ("Q2", "$7")]),
    ("Q1, +24; Q3, -7", [("Q1", "+24"), ("Q3", "-7")]),
])
def test_table_does_not_reassign_values_or_hide_qualifiers(rows, pairs):
    with pytest.raises(ValueError):
        _rolling("Operating income in millions of dollars: " + rows, pairs)

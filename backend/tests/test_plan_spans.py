"""Only the cited row of a single dated series may supply each plan operand."""
import pytest

from app.services.alert_measurements import extract_measurement
from app.services.calculation_engine import Plan, Step
from app.services.calculation_grounding import verify_plan


def _rolling(source, pairs):
    facts = {"fact1": source}
    conditions = {"break1": "I exit if operating income totals less than $20 million over two consecutive quarters."}
    measurement = dict(
        condition_id="break1", metric="operating income", threshold="$20 million", operator="<",
        kind="level", cadence="quarter", count=2, calculation="sum",
        readings=[dict(fact_id="fact1", period=p, metric="operating income" if not i else "",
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

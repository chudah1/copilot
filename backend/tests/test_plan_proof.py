"""Exercise source-to-exit proofs at the provider boundary, including near misses."""
import json

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.ai_monitor import _parse_classification_response


def assess(target, stop, facts, rows, steps, *, metric, threshold, operator, cadence, outputs=None,
           condition="must1", kind="level", calculation="ratio"):
    payload = dict(scope="direct", basis="breach", trigger="decisive", stage="completed", direction="threatens",
                   condition_ids=["must1", "break1"], observation_ids=[f"fact{i+1}" for i in range(len(facts))],
                   analysis="An unsupported claim: 999%.",
                   measurement=dict(condition_id=condition, metric=metric, threshold=threshold, operator=operator,
                                    cadence=cadence, kind=kind, count=len(outputs or [1]), calculation=calculation,
                                    readings=[dict(fact_id=f"fact{i}", quantity=q, metric=m, period=p, status="actual")
                                              for i, q, m, p in rows]),
                   plan=dict(steps=[dict(operation=op, inputs=refs.split()) for op, refs in steps],
                             outputs=outputs or [f"s{len(steps)}"]))
    result = _parse_classification_response(json.dumps(payload), conditions=("A case.", target, stop),
                                            event=" ".join(facts))
    if result.calculation:
        assert result.severity == "thesis_breaking" and "999%" not in result.analysis
        return CalculationReceipt.model_validate(result.calculation).results
    assert result.severity != "thesis_breaking"


@pytest.mark.parametrize("period, metric, amount, expected", [
    ("second half", "shipping costs", "$540", ["5.2"]),
    ("first half", "shipping costs", "$540", None),
    ("second half", "rent", "$540", None),
    ("second half", "shipping losses", "$540", None),
    ("second half", "foreign shipping costs", "$540", None),
    ("second half", "shipping costs", "$480", None),  # exactly on the limit
])
def test_weighted_cost_has_complete_coverage_on_both_sides(period, metric, amount, expected):
    assert assess(
        "Across both halves together, shipping costs must stay at or below $5 per parcel.",
        "I exit if full-year cost per parcel goes over $5.",
        ["The first half included 200 parcels and $1,020 in shipping costs.",
         f"In the {period} we shipped 100 parcels and paid {amount} in {metric}."],
        [(1, "$1,020", "shipping costs", "first half"), (2, amount, metric, period),
         (1, "200", "parcels", "first half"), (2, "100", "parcels", period)],
        [("add", "r1 r2"), ("add", "r3 r4"), ("divide", "s1 s2")],
        metric="shipping costs", threshold="$5", operator="<=", cadence="year",
    ) == expected


@pytest.mark.parametrize("direction, first, second, expected", [
    ("s2 s1", "r2 r1", "r4 r3", ["15"]),
    ("s1 s2", "r2 r1", "r4 r3", None),
    ("s2 s1", "r1 r2", "r4 r3", None),
    ("s2 s1", "r2 r1", "r4 r1", None),
])
@pytest.mark.parametrize("metric, kind", [("adverse gap", "level"),
                                           ("growth in fees must keep pace with growth in expenses", "decrease")])
def test_growth_gap_requires_direction_and_chronology(direction, first, second, expected, metric, kind):
    assert assess(
        "Annual growth in fees must keep pace with growth in expenses.",
        "An adverse gap of more than eight percentage points in the annual comparison would break my case.",
        ["Annual fees rose from $80 to $84.", "Expenses rose from $100 to $120 over the same year."],
        [(1, "$80", "fees", ""), (1, "$84", "fees", ""),
         (2, "$100", "Expenses", ""), (2, "$120", "Expenses", "over the same year")],
        [("change", first), ("change", second), ("points", direction)], metric=metric, kind=kind,
        condition="break1", threshold="eight percentage points", operator=">", calculation="change", cadence="year",
    ) == expected


@pytest.mark.parametrize("day, base, first, expected", [
    ("June 30", "current", "r1 r2", ["90", "92"]),
    ("June 15", "current", "r1 r2", None),
    ("June 30", "overdue", "r1 r2", None),
    ("June 30", "current", "r2 r1", None),
])
def test_timed_shares_bind_each_series_by_date(day, base, first, expected):
    assert assess(
        "Each quarter I compare cash collected on current service invoices with the face value of those invoices.",
        "Two consecutive quarters below 95% collected on time would change my mind.",
        ["Service invoices were £100 in the March quarter and £200 in the June quarter.",
         f"Cash collected on {base} invoices was £90 by March 31 and £184 by {day}."],
        [(2, "£90", "Cash collected", "March 31"), (1, "£100", "Service invoices", "March quarter"),
         (2, "£184", "Cash collected", day), (1, "£200", "Service invoices", "June quarter")],
        [("percentage", first), ("percentage", "r3 r4")], outputs=["s1", "s2"], metric="collected on time",
        condition="break1", threshold="95%", operator="<", cadence="quarter",
    ) == expected


@pytest.mark.parametrize("base, offset, state, expected", [
    ("original principal", "recoveries", "closed", ["2"]),
    ("unpaid balance", "recoveries", "closed", None),
    ("summer cohort original principal", "recoveries", "closed", None),
    ("original principal", "fees", "closed", None),
    ("original principal", "recoveries", "open", None),
])
def test_net_rate_needs_a_closed_population_and_original_base(base, offset, state, expected):
    assert assess(
        "After recoveries, final losses for each quarterly cohort must be at most 180 basis points of original principal.",
        "I would sell on a settled cohort above that ceiling.",
        [f"The winter cohort is {state}.", f"The {base} was £10,000.",
         f"Gross losses were £250 and {offset} were £50."],
        [(3, "£250", "Gross losses", "winter cohort"), (3, "£50", offset, "winter cohort"),
         (2, "£10,000", base, "winter cohort")],
        [("subtract", "r1 r2"), ("percentage", "s1 r3")], metric="final losses",
        threshold="180 basis points", operator="<=", cadence="quarter",
    ) == expected


@pytest.mark.parametrize("wording", [
    "I never exit if annual warranty costs as a share of product sales exceed 6%.",
    "I exit if annual warranty costs as a share of product sales exceed 6% unless insured.",
    "I exit if annual warranty costs as a share of product sales exceed 6% and revenue falls.",
])
def test_legacy_comparisons_cannot_override_unverified_qualifications(wording):
    assert not assess(
        "Annual costs matter.", wording, ["Warranty costs were $8 in 2026.", "Product sales were $100 in 2026."],
        [(1, "$8", "Warranty costs", "2026"), (2, "$100", "Product sales", "2026")],
        [("percentage", "r1 r2")], metric="warranty costs as a share of product sales",
        condition="break1", threshold="6%", operator=">", cadence="year",
    )


@pytest.mark.parametrize("subtract, base, ok", [
    ("r5 s3", "r5", True), ("s3 r5", "r5", False), ("r5 s3", "s3", False),
])
def test_fractional_decline_is_relative_to_prior_not_current(subtract, base, ok):
    result = assess(
        "I count members still active after 10 days across the first two quarters at the same sites.",
        "A fall of more than 15% against last year's first half on that measure would end my case.",
        ["The continuing sites reported 60 members in Q1 and 40 in Q2.",
         "Of those members, 8 and 12 respectively cancelled in the first 10 days.",
         "One year earlier the same sites had 100 first-half members still active on day 10."],
        [(1, "60", "members", "Q1"), (2, "8", "8", "first 10 days"),
         (1, "40", "members", "Q2"), (2, "12", "12", "first 10 days"),
         (3, "100", "first-half members", "One year earlier")],
        [("subtract", "r1 r2"), ("subtract", "r3 r4"), ("add", "s1 s2"),
         ("subtract", subtract), ("percentage", "s4 " + base)],
        metric="members still active after 10 days", condition="break1", threshold="15%", operator=">",
        cadence="other", calculation="sum", kind="decrease",
    )
    assert result == (["20"] if ok else None)

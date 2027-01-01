"""An arithmetic match cannot compensate for swapped cohorts or series."""
import pytest

from app.services.alert_measurements import Measurement
from app.services.calculation_engine import Plan, Step, validate_shape
from app.services.plan_change import change_periods
from app.services.plan_operands import bind_operands
from app.services.plan_predicate import bind_predicate


def _periods(definition, stop, facts, rows, steps, **fields):
    facts = {f"fact{i}": f for i, f in enumerate(facts, 1)}
    test = Measurement(condition_id="break1", count=1, operator=">",
                       readings=[dict(fact_id=f"fact{i}", quantity=q, metric=m, period=p, status="actual")
                                 for i, q, m, p in rows], **fields)
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=[f"s{len(steps)}"])
    validate_shape(plan, len(rows))
    pred = bind_predicate(test, {"must1": definition, "break1": stop})
    return change_periods(test, pred, plan, bind_operands(test, facts), facts)


def _cohorts(*, quarter="Q2", days=45, old_days=45, previous="first", action="cancelled",
             link="respectively", timing="One year earlier", offset=False, basis="same", count="members",
             extra="", scope="sites", when="in", sub="members"):
    return _periods(
        "I count members still active after 45 days across the first two quarters together at the same sites.",
        "A fall of more than 9% against last year's first half on that measure would end my case.",
        [f"The continuing sites reported 520 members in Q1 and 450 in {quarter}.",
         f"Of these {sub}, 50 and 42 {extra}{link} {action} {when} the first {days} days.",
         f"{timing} the {basis} {scope} had 1,100 {previous}-half {count} still active on day {old_days}."],
        [(1, "520", "members", "Q1"), (2, "50", "50", f"first {days} days"),
         (1, "450", "members", quarter), (2, "42", "42", f"first {days} days"),
         (3, "1,100", f"{previous}-half {count}", timing)],
        [("subtract", "r1 r4" if offset else "r1 r2"), ("subtract", "r3 r2" if offset else "r3 r4"),
         ("add", "s1 s2"), ("change", "s3 r5")],
        metric="members still active after 45 days", threshold="9%", kind="decrease",
        cadence="other", calculation="sum")


def test_matching_cohorts_collapse_to_one_current_period():
    a, b, c, d, previous = _cohorts()
    assert a == b == c == d and a > previous


@pytest.mark.parametrize("change", [
    {"quarter": "Q3"}, {"days": 90}, {"old_days": 30}, {"previous": "second"},
    {"action": "renewed"}, {"link": ""}, {"timing": "Two years earlier"},
    {"offset": True}, {"basis": "new"}, {"count": "applications"},
    {"extra": "and 60 "}, {"scope": "customers"}, {"when": "after"}, {"sub": "directors"},
    {"scope": "overseas sites"},
])
def test_cohort_comparison_requires_matched_window_and_scope(change):
    with pytest.raises(ValueError):
        _cohorts(**change)


def _spread(*, window="year", metric="freight", comparison="keep pace with", gap="adverse",
            change="Annual", note="", cadence="year"):
    scope = {"year": "annual", "quarter": "quarterly", "month": "monthly"}[cadence]
    return _periods(
        f"{scope} growth in billings must {comparison} the growth in freight.",
        f"An {gap} gap of more than 3 percentage points in the {scope} comparison would end my case.",
        [f"{change} billings rose from $110 to $130.",
         f"Our {metric} rose from $50 to $70 over the same {window}{note}."],
        [(1, "$110", "billings", ""), (1, "$130", "billings", ""),
         (2, "$50", metric, ""), (2, "$70", metric, f"over the same {window}")],
        [("change", "r2 r1"), ("change", "r4 r3"), ("points", "s2 s1")],
        metric=f"{gap} gap", threshold="3 percentage points", kind="level", cadence=cadence,
        calculation="change")


@pytest.mark.parametrize("window, change", [("year", "Annual"), ("quarter", "Quarterly"), ("month", "Monthly")])
def test_growth_uses_same_window(window, change):
    a, b, c, d = _spread(cadence=window, window=window, change=change)
    assert a == c and b == d and a < b


@pytest.mark.parametrize("change", [
    {"window": "month"}, {"metric": "fees"}, {"metric": "foreign freight"},
    {"comparison": "lag"}, {"gap": "favourable"},
    {"change": "Quarterly"}, {"note": " in a different region"}, {"note": " for overseas customers"},
])
def test_growth_gap_ambiguity(change):
    with pytest.raises(ValueError):
        _spread(**change)


@pytest.mark.parametrize("required, observed, scope, valid", [
    ("shipment", "shipment", "identical deliveries", True),
    ("customer", "shipment", "identical deliveries", False),
    ("shipment", "customer", "identical deliveries", False),
    ("shipment", "shipment", "same foreign portfolio", False),
])
def test_growth_gap_preserves_denominator_and_common_scope(required, observed, scope, valid):
    def periods():
        return _periods(
            f"Annual growth in fees per {required} must keep pace with growth in costs per shipment.",
            "An adverse gap of more than 2 percentage points in the annual comparison ends the case.",
            ["Average annual fees on that group rose from $30 to $33.",
             f"Costs per {observed} on the {scope} rose from $10 to $15 over the same year."],
            [(1, "$30", "fees", ""), (1, "$33", "fees", ""), (2, "$10", "Costs", ""),
             (2, "$15", "Costs", "over the same year")],
            [("change", "r2 r1"), ("change", "r4 r3"), ("points", "s2 s1")],
            metric="adverse gap", threshold="2 percentage points", kind="level", cadence="year",
            calculation="change")
    if valid:
        assert periods() == [0, 1, 0, 1]
    else:
        with pytest.raises(ValueError):
            periods()


def test_three_quarter_cohort_uses_the_entire_comparison_window():
    periods = _periods(
        "The same centres need members still active after 6 weeks across the first three quarters.",
        "A drop of more than 7% compared to the previous year's first three quarters on that measure ends my case.",
        ["Continuing centres recorded 200 members in Q1, 210 in Q2 and 220 in Q3.",
         "Of these members 31, 34 and 39 respectively withdrew within 6 weeks.",
         "Last year the same centres saw 700 members still active at week 6 across the first three quarters."],
        [(1, "200", "members", "Q1"), (2, "31", "31", "6 weeks"),
         (1, "210", "210", "Q2"), (2, "34", "34", "6 weeks"),
         (1, "220", "220", "Q3"), (2, "39", "39", "6 weeks"),
         (3, "700", "members", "Last year")],
        [("subtract", "r1 r2"), ("subtract", "r3 r4"), ("subtract", "r5 r6"),
         ("add", "s1 s2 s3"), ("change", "s4 r7")], metric="drop", threshold="7%",
        kind="decrease", cadence="quarter", calculation="sum")
    assert periods == [1, 1, 1, 1, 1, 1, 0]

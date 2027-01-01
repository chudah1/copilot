import pytest

from app.services.alert_measurements import extract_measurement
from app.services.calculation_engine import Plan, Step
from app.services.change_grounding import resolve_change


def _assess(stop, definition, facts, rows, steps, *, metric, threshold, operator, kind, cadence="year"):
    conditions = {"must1": definition, "break1": stop}
    facts = {f"fact{i}": fact for i, fact in enumerate(facts, 1)}
    readings = [dict(fact_id=f"fact{i}", metric=name, quantity=value, period=period, status="actual")
                for i, name, value, period in rows]
    data = extract_measurement(dict(condition_id="break1", metric=metric, threshold=threshold,
                                    operator=operator, kind=kind, cadence=cadence, count=1,
                                    calculation="change", readings=readings), conditions=conditions, facts=facts)
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=[f"s{len(steps)}"])
    return resolve_change(data, plan, conditions=conditions, facts=facts)


@pytest.mark.parametrize("component,included,subject,expect", [
    ("15", "including", "contract volume", True), ("10", "including", "contract volume", False),
    ("15", "excluding", "contract volume", False), ("15", "forecast to include", "contract volume", False),
    ("15", "including", "profit", False),
])
def test_scope_adjustment_must_be_included_and_cross_the_limit(component, included, subject, expect):
    receipt = _assess(
        f"I exit if full-year {subject} falls by more than 10% on that same basis.",
        "Annual organic contract volume should grow on a constant base.",
        [f"For the completed year contract volume was 100 contracts, {included} {component} on acquired accounts.",
         "Last year's 100 contracts all came from the continuing business."],
        [(1, "contract volume", "100 contracts", "completed year"),
         (1, "acquired accounts", component, "completed year"),
         (2, "contracts", "100 contracts", "Last year")],
        [("subtract", "r1 r2"), ("change", "s1 r3")],
        metric="contract volume", threshold="10%", operator=">", kind="decrease")
    assert bool(receipt) == expect
    if receipt:
        assert receipt["results"] == ["15"]


@pytest.mark.parametrize("quarter,fx,prior,duration,qualifier,expect", [
    ("Q2 2025", "boost", "sales", "one quarter", "", True),
    ("Q1 2025", "boost", "sales", "one quarter", "", False),
    ("Q2 2025", "drag", "sales", "one quarter", "", False),
    ("Q2 2025", "boost", "foreign sales", "one quarter", "", False),
    ("Q2 2025", "boost", "sales", "two quarters", "", False),
    ("Q2 2025", "boost", "sales", "one quarter", " below -10%", False),
    ("Q2 2025", "boost", "sales", "one quarter", " if costs also rise", False),
    ("Q2 2025", "boost", "sales", "one quarter", " in earnings", False),
])
def test_growth_below_zero_requires_positive_adjustments_and_matching_prior(quarter, fx, prior, duration, qualifier, expect):
    receipt = _assess(
        f"I exit on {duration} of negative year-over-year growth{qualifier} on that adjusted basis.",
        "Quarterly sales must grow year over year after excluding currency movements and acquisitions.",
        [f"Q2 2026 sales totaled £110 million against {prior} of £100 million in {quarter}.",
         f"The sales bridge attributed £8 million of this quarter's sales to acquisitions and a £4 million {fx} to exchange rates."],
        [(1, "sales", "£110 million", "Q2 2026"), (2, "sales", "£8 million", "this quarter"),
         (2, "exchange rates", "£4 million", "this quarter"), (1, prior, "£100 million", quarter)],
        [("subtract", "r1 r2"), ("subtract", "s1 r3"), ("change", "s2 r4")],
        metric="Quarterly sales", threshold="negative year-over-year growth", operator="<", kind="increase",
        cadence="quarter")
    assert bool(receipt) == expect
    if receipt:
        assert receipt["results"] == ["-2"] and receipt["threshold"] == "0%"


def test_growth_requires_all_named_adjustments():
    assert not _assess(
        "I exit if adjusted sales decline by more than 6% year over year.",
        "Sales must be measured after excluding currency movements and acquisitions.",
        ["Q2 2026 sales were £102 million against £100 million in Q2 2025.",
         "The sales bridge attributed £12 million of this quarter's sales to acquisitions."],
        [(1, "sales", "£102 million", "Q2 2026"), (2, "sales", "£12 million", "this quarter"),
         (1, "sales", "£100 million", "Q2 2025")],
        [("subtract", "r1 r2"), ("change", "s1 r3")],
        metric="sales", threshold="6%", operator=">", kind="decrease", cadence="quarter")


@pytest.mark.parametrize("prior,link,bridge,period,expect", [
    ("Q1 2024", "versus", "net sales", "this quarter", True),
    ("Q2 2024", "versus", "net sales", "this quarter", False),
    ("Q1 2024", "versus overseas sales of", "net sales", "this quarter", False),
    ("Q1 2024", "against", "operating profit", "this quarter", False),
    ("Q1 2024", "against", "net sales", "prior quarter", False),
])
def test_dated_labels_can_share_one_reported_subject_only(prior, link, bridge, period, expect):
    conditions = {"must1": "Quarterly net sales should grow after excluding acquisitions and currency.",
                  "break1": "I exit on one quarter of negative year-over-year growth on that adjusted basis."}
    facts = {"fact1": f"Q1 2025 net sales were £110 million {link} £100 million in {prior}.",
             "fact2": f"The {bridge} bridge attributed £8 million of {period}'s revenue to acquisitions "
                      "and a £4 million boost to exchange rates."}
    rows = [("fact1", "Q1 2025 net sales", "£110 million", "Q1 2025"),
            ("fact2", "revenue to acquisitions", "£8 million", period),
            ("fact2", "boost to exchange rates", "£4 million", period),
            ("fact1", prior + " net sales", "£100 million", prior)]
    raw = dict(condition_id="break1", metric="Quarterly net sales", threshold="negative year-over-year growth",
               operator="<", kind="increase", cadence="quarter", count=1, calculation="change",
               readings=[dict(fact_id=i, metric=m, quantity=q, period=p, status="actual") for i, m, q, p in rows])
    plan = Plan(steps=[Step(operation="subtract", inputs=["r1", "r2"]),
                       Step(operation="subtract", inputs=["s1", "r3"]),
                       Step(operation="change", inputs=["s2", "r4"])], outputs=["s3"])
    receipt = resolve_change(raw, plan, conditions=conditions, facts=facts)
    assert bool(receipt) == expect
    if receipt:
        assert receipt["results"] == ["-2"] and receipt["inputs"][-1]["metric"] == "net sales"
        assert raw["readings"][-1]["metric"] == prior + " net sales"


def test_malformed_change_does_not_create_a_receipt():
    plan = Plan(steps=[Step(operation="change", inputs=["r1", "r2"])], outputs=["s1"])
    malformed = {"calculation": "change", "count": 1, "readings": [None, {}]}
    assert resolve_change(malformed, plan, conditions={}, facts={}) is None


@pytest.mark.parametrize("new,category,subject,reverse,expect", [
    ("105", "that category", "units", False, True), ("103", "that category", "units", False, False),
    ("105", "another category", "units", False, False), ("105", "that category", "units", True, False),
    ("105", "that category", "profits", False, False),
    ("105", "that category last month", "units", False, False),
])
def test_relative_growth_is_a_spread_not_an_absolute_change(new, category, subject, reverse, expect):
    source_metric = f"Domestic wholesale {subject}"
    receipt = _assess(
        "I exit if full-year unit growth trails the market by more than five percentage points.",
        "Annual domestic wholesale unit growth should match the industry.",
        [f"{source_metric} for the calendar year were 98 versus 100 the prior year.",
         f"Industry totals for {category} rose from 100 to {new}."],
        [(1, source_metric, "98", "calendar year"),
         (1, source_metric, "100", "prior year"),
         (2, "Industry totals", new, "calendar year"), (2, "Industry totals", "100", "prior year")],
        [("change", "r1 r2"), ("change", "r3 r4"), ("points", "s2 s1" if reverse else "s1 s2")],
        metric="unit growth", threshold="five percentage points", operator="<", kind="decrease")
    assert bool(receipt) == expect
    if receipt:
        assert receipt["results"] == ["7"] and receipt["unit"] == "points"

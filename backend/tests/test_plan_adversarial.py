"""A numerically plausible result still needs the right evidence and formula."""
import pytest

from app.services.calculation_engine import Plan, Step
from app.services.calculation_grounding import verify_plan


def _check(stop, metric, threshold, op, calculation, operation, rows, *, reverse=False):
    readings = [
        dict(fact_id=key, metric=name, quantity=value, period=period, status="actual")
        for key, (name, value, period, _) in rows.items()
    ]
    test = dict(condition_id="break1", metric=metric, threshold=threshold, operator=op,
                kind="level", cadence="quarter" if calculation == "sum" else "year",
                count=2 if calculation == "sum" else 1, calculation=calculation, readings=readings)
    inputs = ["r2", "r1"] if reverse else ["r1", "r2"]
    plan = Plan(steps=[Step(operation=operation, inputs=inputs)], outputs=["s1"])
    return verify_plan(plan, test, conditions={"break1": stop},
                       facts={k: row[-1] for k, row in rows.items()})


def _share(*, reverse=False, threshold="6%", quoted="$8 million", actual="were", currency="$", operation="percentage",
           period="2026", date="2026", cost="warranty costs"):
    return _check(
        "I exit if annual warranty costs as a share of product sales exceed 6%.",
        "warranty costs as a share of product sales", threshold, ">", "ratio", operation,
        {"fact1": (cost, quoted, period, f"{cost} {actual} $8 million in {date}."),
         "fact2": ("product sales", f"{currency}100 million", "2026",
                   f"Product sales were {currency}100 million in 2026.")}, reverse=reverse,
    )


@pytest.mark.parametrize("change", [
    {"reverse": True},  # 8/100 and 100/8 both pass the inequality, only one is the user's test.
    {"threshold": "7%"},
    {"quoted": "$9 million"},
    {"actual": "are forecast to reach"},
    {"currency": "£"},
    {"cost": "freight costs"},
    {"period": "", "date": "2025"},
    {"date": "Q1 2026"},
    {"period": "2025", "date": "2025"},
])
def test_even_a_plausible_breach_requires_correct_operands(change):
    with pytest.raises(ValueError):
        _share(**change)


def _orders(*, segment="Domestic", period="Q3 2026"):
    return _check(
        "I exit if domestic orders total less than $50 million over two consecutive quarters.",
        "domestic orders", "$50 million", "<", "sum", "rolling_sum",
        {"fact1": ("domestic orders", "$21 million", "Q2 2026", "Domestic orders were $21 million in Q2 2026."),
         "fact2": (f"{segment} orders", "$26 million", period, f"{segment} orders were $26 million in {period}.")},
    )


def test_source_backed_ratio_and_rolling_total_pass():
    assert _share()
    assert _orders()


def test_combining_two_misses_cannot_create_a_breach():
    with pytest.raises(ValueError):
        _check("I exit if total losses exceed $50 million for two consecutive quarters.",
               "total losses", "$50 million", ">", "sum", "rolling_sum",
               {"fact1": ("total losses", "$26 million", "Q2 2026", "Total losses were $26 million in Q2 2026."),
                "fact2": ("total losses", "$27 million", "Q3 2026", "Total losses were $27 million in Q3 2026.")})


def test_written_percentage_determines_the_scale_of_a_quotient():
    receipt = _share(operation="divide")
    assert receipt["results"] == ["8"] and receipt["plan"]["steps"][0]["operation"] == "percentage"
    with pytest.raises(ValueError):
        _share(operation="divide", reverse=True)


@pytest.mark.parametrize("company,benchmark,subject,expected", [
    ("2%", "8%", "exports", True),
    ("8%", "2%", "exports", False),
    ("2%", "8%", "imports", False),
    ("2%", "7%", "exports", False),
])
def test_shortfall_order_comes_from_the_written_comparison_not_model_order(company, benchmark, subject, expected):
    conditions = {"must1": "Quarterly export growth must track the regional peer index.",
                  "break1": "I exit if Atlas trails that index by more than 5 percentage points in a quarter."}
    facts = {"fact1": f"Q4 2026 growth in {subject} was {company} for Atlas and {benchmark} for the regional peer index."}
    readings = [dict(fact_id="fact1", metric=label, quantity=q, period="Q4 2026", status="actual")
                for label, q in [("regional peer index", benchmark), ("Atlas", company)]]
    measurement = dict(condition_id="break1", metric="Atlas trails that index", threshold="5 percentage points",
                       operator=">", kind="decrease", cadence="quarter", count=1, calculation="direct", readings=readings)
    plan = Plan(steps=[Step(operation="points", inputs=["r1", "r2"])], outputs=["s1"])
    if expected:
        receipt = verify_plan(plan, measurement, conditions=conditions, facts=facts)
        assert receipt["results"] == ["6"] and receipt["plan"]["steps"][0]["inputs"] == ["r2", "r1"]
    else:
        with pytest.raises(ValueError):
            verify_plan(plan, measurement, conditions=conditions, facts=facts)


@pytest.mark.parametrize("operation", ["average", "add"])
@pytest.mark.parametrize("exit_text,verified", [
    ("I exit on a two-quarter average below 12%.", True),
    ("I exit on a two-quarter average below 10%.", False),
    ("I exit if average refunds fall below 12% for two consecutive quarters.", False),
    ("I exit if the rate is 12%.", False),
])
def test_rolling_mean_can_bind_a_separately_cited_limit(exit_text, verified, operation):
    conditions = {"must1": "Average repeat orders must stay at least 12%.", "break1": exit_text}
    facts = {"fact1": "Repeat orders were 9% in Q4 2026.", "fact2": "Repeat orders were 13% in Q1 2027."}
    readings = [dict(fact_id=key, metric="Repeat orders", quantity=value, period=date, status="actual")
                for key, value, date in [("fact1", "9%", "Q4 2026"), ("fact2", "13%", "Q1 2027")]]
    measurement = dict(condition_id="must1", metric="average repeat orders", threshold="12%", operator=">=",
                       kind="level", cadence="quarter", count=2, calculation="direct", readings=readings)
    plan = Plan(steps=[Step(operation=operation, inputs=["r1", "r2"])], outputs=["s1"])
    if verified:
        receipt = verify_plan(plan, measurement, conditions=conditions, facts=facts)
        assert receipt["condition"] == exit_text and receipt["operator"] == "<"
        assert receipt["results"] == ["11"]
        assert receipt["plan"]["steps"][0]["operation"] == "rolling_average"
    else:
        with pytest.raises(ValueError):
            verify_plan(plan, measurement, conditions=conditions, facts=facts)


@pytest.mark.parametrize("prior,scope,verified", [
    ("Q3 2025", "Domestic", True), ("Q2 2026", "Domestic", False),
    ("Q3 2025", "International", False),
])
def test_change_uses_comparable_periods_and_scope(prior, scope, verified):
    stop = "I exit if quarterly domestic sales fall by more than 5% year over year."
    measurement = dict(condition_id="break1", metric="domestic sales", threshold="5%",
                       operator=">", kind="decrease", cadence="quarter", count=1, calculation="change",
                       readings=[dict(fact_id=f"fact{i}", metric=f"{region} sales", quantity=f"${n}m",
                                      period=date, status="actual")
                                 for i, region, n, date in [(1, "Domestic", 80, "Q3 2026"), (2, scope, 100, prior)]])
    plan = Plan(steps=[Step(operation="change", inputs=["r1", "r2"])], outputs=["s1"])
    facts = {"fact1": "Domestic sales were $80m in Q3 2026.", "fact2": f"{scope} sales were $100m in {prior}."}
    def run():
        return verify_plan(plan, measurement, conditions={"break1": stop}, facts=facts)
    if verified:
        assert run()["results"] == ["20"]
    else:
        with pytest.raises(ValueError):
            run()


@pytest.mark.parametrize("change", [{"segment": "International"}, {"period": "Q4 2026"}])
def test_window_cannot_swap_the_segment_or_skip_a_quarter(change):
    with pytest.raises(ValueError):
        _orders(**change)

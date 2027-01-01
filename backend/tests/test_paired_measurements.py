"""Paired reports may omit the second metric labels, never the evidence."""
import pytest

from app.schemas.calculation import CalculationReceipt
from app.services.calculation_engine import Plan, Step
from app.services.paired_measurements import resolve_pairs


def _row(i, amounts, periods, labels):
    return [dict(fact_id=f"fact{i}", quantity=q, period=p, metric=m, status="actual")
            for q, p, m in zip(amounts, periods, labels, strict=True)]


def _resolve(conditions, facts, rows, steps, *, op, threshold, kind="level", metric=None, count=2):
    plan = Plan(steps=[Step(operation=k, inputs=v.split()) for k, v in steps],
                outputs=["s1", "s2"] if len(steps) == 2 else [f"s{len(steps)}"])
    raw = dict(condition_id="must1" if kind == "level" else "break1", metric=metric or conditions["must1"],
               threshold=threshold, operator=op, cadence="quarter", kind=kind, count=count,
               readings=rows, calculation="ratio" if op == "<=" else "change")
    result = resolve_pairs(raw, plan, facts=facts, conditions=conditions)
    return CalculationReceipt.model_validate(result) if result else None


@pytest.mark.parametrize("connector,previous,opposite,valid", [
    ("respectively", "Q4 2026", False, True),
    ("respectively", "Q3 2026", False, False),
    ("respectively", "Q4 2026", True, False),
    ("in reverse order", "Q4 2026", False, False),
    ("respectively for another division", "Q4 2026", False, False),
    ("respectively, as projected", "Q4 2026", False, False),
])
def test_repeated_ratio_needs_adjacent_dates_and_unchanged_operand_order(connector, previous, opposite, valid):
    conditions = {"must1": "Quarterly warranty costs stay at or below 12% of sales.",
                  "break1": "I exit if that share exceeds 12% in two consecutive quarters."}
    facts = {"fact1": "Warranty costs of $36 million on sales of $240 million for Q1 2027.",
             "fact2": f"The prior table showed $18 million and $120 million, {connector}, for {previous}."}
    rows = _row(1, ["$36 million", "$240 million"], ["Q1 2027"] * 2, ["warranty costs", "sales"])
    rows += _row(2, ["$18 million", "$120 million"], [previous] * 2, ["", ""])
    receipt = _resolve(conditions, facts, rows, [("percentage", "r1 r2"), ("percentage", "r4 r3" if opposite else "r3 r4")],
                       threshold="12%", op="<=")
    assert bool(receipt) == valid
    if receipt:
        assert receipt.results == ["15", "15"]
        assert receipt.operator == ">"


@pytest.mark.parametrize("prior,qualifier,expected", [
    ("£25", "", True), ("£20", "", False), ("$25", "", False),
    ("£25", " in 2023", False), ("£25", " and costs above £40", False),
])
def test_repeated_net_amount_binds_definition_and_separate_limit(prior, qualifier, expected):
    conditions = {"must1": "I track delivery revenue per order after subtracting distribution costs.",
                  "must2": "It must be at least £30.",
                  "break1": f"Two consecutive quarters below £30 per order on that basis{qualifier} would end my case."}
    facts = {"fact1": "Quarterly delivery revenue averaged £60 per order with distribution costs of £32 per order.",
             "fact2": f"The preceding quarter's corresponding figures were £50 and {prior}."}
    rows = _row(1, ["£60", "£32"], ["", ""], ["delivery revenue", "distribution costs"])
    rows += _row(2, ["£50", prior], ["preceding quarter"] * 2, ["corresponding figures"] * 2)
    receipt = _resolve(conditions, facts, rows, [("subtract", "r1 r2"), ("subtract", "r3 r4")],
                       threshold="£30", op=">=")
    assert bool(receipt) == expected
    if receipt:
        assert receipt.results == ["28", "25"]


@pytest.mark.parametrize("prior,prefix,denominator,valid", [
    ("Q1 2026", "It also listed", "r2", True),
    ("Q1 2025", "It also listed", "r2", False),
    ("Q1 2026", "International sales were", "r2", False),
    ("Q1 2026", "International domestic sales were", "r2", False),
    ("Q1 2026 versus 2025", "It also listed", "r2", False),
    ("Q1 2026", "It also listed", "s1", False),
    ("Q1 2026", "It also listed", "r4", False),
])
def test_growth_gap_requires_same_metric_adjacent_quarters_and_year_ago_denominators(prior, prefix, denominator, valid):
    conditions = {"must1": "Year-over-year growth in quarterly domestic sales must hold up.",
                  "break1": "I exit if that growth rate falls by more than 8 percentage points from the prior quarter."}
    facts = {"fact1": "The release listed domestic sales of $110 in Q2 2027 versus $100 in Q2 2026.",
             "fact2": f"{prefix} $60 in Q1 2027 versus $50 in {prior}."}
    rows = _row(1, ["$110", "$100"], ["Q2 2027", "Q2 2026"], ["domestic sales"] * 2)
    rows += _row(2, ["$60", "$50"], ["Q1 2027", prior.split(" versus ")[0]], ["domestic sales"] * 2)
    steps = [("subtract", "r1 r2"), ("percentage", f"s1 {denominator}"),
             ("subtract", "r3 r4"), ("percentage", "s3 r4"), ("subtract", "s4 s2")]
    receipt = _resolve(conditions, facts, rows, steps, threshold="8 percentage points", op=">", kind="decrease")
    assert bool(receipt) == valid
    if receipt:
        assert receipt.results == ["10"]
        assert [s.operation for s in receipt.plan.steps] == ["change", "change", "points"]
        unused = [("change", "r1 r2"), ("change", "r3 r4"), ("add", "r1 r2"), ("points", "s1 s2")]
        assert not _resolve(conditions, facts, rows, unused, threshold="8 percentage points", op=">", kind="decrease")
        conditions["break1"] = conditions["break1"].replace("that growth rate", "operating margin")
        assert not _resolve(conditions, facts, rows, steps, threshold="8 percentage points", op=">", kind="decrease")


@pytest.mark.parametrize("previous_first,comparison", [(True, "s1 s2"), (True, "s2 s1"), (False, "s2 s1")])
def test_growth_gap_binds_current_and_previous_to_dates_not_the_order_of_steps(previous_first, comparison):
    conditions = {"must1": "Year-over-year growth in regional revenue must hold up.",
                  "break1": "I exit if that growth rate falls by more than 9 percentage points from the previous quarter."}
    facts = {"fact1": "The report listed regional revenue of £115 in Q1 2027 versus £100 in Q1 2026.",
             "fact2": "It also reported £66 in Q4 2026 versus £50 in Q4 2025."}
    previous = _row(2, ["£66", "£50"], ["Q4 2026", "Q4 2025"], ["regional revenue"] * 2)
    current = _row(1, ["£115", "£100"], ["Q1 2027", "Q1 2026"], ["regional revenue"] * 2)
    steps = [("change", "r1 r2"), ("change", "r3 r4"), ("points", comparison)]
    rows = previous + current if previous_first else current + previous
    metric = ("growth rate" if comparison == "s2 s1" else "that growth rate") if previous_first else None
    receipt = _resolve(conditions, facts, rows, steps, count=1, metric=metric,
                       threshold="more than 9 percentage points", op=">", kind="decrease")
    assert receipt and receipt.results == ["17"]
    assert [r.quantity for r in receipt.inputs] == [r["quantity"] for r in rows]
    assert receipt.plan.steps[-1].inputs == (["s2", "s1"] if previous_first else ["s1", "s2"])


@pytest.mark.parametrize("current,prior_base,label,operands,threshold", [
    ("€140", "Q2 2025", "service income", "r3 r4", "8 percentage points"),  # growth accelerated
    ("€112", "Q2 2025", "service income", "r3 r4", "8 percentage points"),  # strict boundary
    ("€105", "Q2 2024", "service income", "r3 r4", "8 percentage points"),
    ("€105", "Q2 2025", "product income", "r3 r4", "8 percentage points"),
    ("€105", "Q2 2025", "service income", "r3 r2", "8 percentage points"),
    ("€105", "Q2 2025", "service income", "r3 r4", "4 percentage points"),
])
def test_one_gap_cannot_relax_source_or_threshold_checks(current, prior_base, label, operands, threshold):
    conditions = {"must1": "Year-over-year growth in service income should be stable.",
                  "break1": "I'll sell if that growth rate drops by more than 8 percentage points from the prior quarter."}
    facts = {"fact1": f"The report listed service income of {current} in Q3 2026 versus €100 in Q3 2025.",
             "fact2": f"It also reported €60 in Q2 2026 versus €50 in {prior_base}."}
    rows = _row(2, ["€60", "€50"], ["Q2 2026", prior_base], [label] * 2)
    rows += _row(1, [current, "€100"], ["Q3 2026", "Q3 2025"], ["service income"] * 2)
    steps = [("change", "r1 r2"), ("change", operands), ("points", "s1 s2")]
    assert not _resolve(conditions, facts, rows, steps, count=1, threshold=threshold, op=">", kind="decrease")

from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.quantity_math import Quantity, evaluate, equivalent


def plan(*steps):
    return Plan(steps=[Step(operation=op, inputs=refs) for op, *refs in (s.split() for s in steps)],
                outputs=[f"s{len(steps)}"])


def test_rates_cancel_only_the_matching_dimension():
    inputs = [Quantity(30, "£/item"), Quantity(5, "kg/item"), Quantity(Fraction(9, 4), "£/kg")]
    expression = plan("multiply r3 r2", "subtract r1 s1")
    assert evaluate(expression, inputs) == Quantity(Fraction(75, 4), "£/item")
    with pytest.raises(ValueError):
        evaluate(expression, [*inputs[:2], Quantity(3, "£/litre")])


def test_time_is_a_dimension_not_an_implicit_multiplier():
    inputs = [Quantity(8000, "€"), Quantity(1500, "€"), Quantity(3, "month")]
    using_rate = plan("divide r2 r3", "divide r1 s1")
    factored = plan("multiply r1 r3", "divide s1 r2")
    assert evaluate(using_rate, inputs) == Quantity(16, "month")
    assert equivalent(using_rate, factored, inputs)


def test_physical_ratio_and_display_percentage_are_consistent():
    inputs = [Quantity(4, "item"), Quantity(15, "item")]
    share = plan("percentage r1 r2")
    ratio = plan("divide r1 r2")
    assert evaluate(share, inputs) == Quantity(Fraction(80, 3), "%")
    assert evaluate(ratio, inputs) == Quantity(Fraction(4, 15), "number")
    assert equivalent(share, ratio, inputs)


def test_weighted_result_requires_the_same_source_pairings_even_for_equal_rates():
    inputs = [Quantity(100, "item"), Quantity(40, "%"), Quantity(200, "item"), Quantity(40, "%")]
    weighted = plan("multiply r1 r2", "multiply r3 r4", "add s1 s2", "add r1 r3", "percentage s3 s4")
    reordered = plan("add r3 r1", "multiply r4 r3", "multiply r2 r1", "add s3 s2", "percentage s4 s1")
    swapped = plan("multiply r1 r4", "multiply r3 r2", "add s1 s2", "add r1 r3", "percentage s3 s4")
    assert evaluate(weighted, inputs) == evaluate(swapped, inputs) == Quantity(40, "%")
    assert equivalent(weighted, reordered, inputs)
    assert not equivalent(weighted, swapped, inputs)


def test_change_requires_a_positive_base_and_distinguishes_points():
    inputs = [Quantity(55, "%"), Quantity(50, "%")]
    change = plan("change r1 r2")
    points = plan("points r1 r2")
    assert evaluate(change, inputs) == Quantity(10, "%")
    assert evaluate(points, inputs) == Quantity(5, "points")
    assert not equivalent(change, points, inputs)
    with pytest.raises(ValueError):
        evaluate(change, [inputs[0], Quantity(0, "%")])


def test_signed_terms_can_be_reordered_not_dropped_or_reversed():
    inputs = [Quantity(20, "$"), Quantity(3, "$"), Quantity(17, "$")]
    net = plan("subtract r1 r3", "subtract s1 r2")
    expenses = plan("add r2 r3", "subtract r1 s1")
    reverse = plan("add r2 r3", "subtract s1 r1")
    assert equivalent(net, expenses, inputs)
    assert not equivalent(net, reverse, inputs)


@pytest.mark.parametrize("op,units", [
    ("add", ["£", "$"]), ("percentage", ["item", "hour"]), ("divide", ["€", "$"]),
    ("add", ["%", "number"]), ("points", ["number", "number"]), ("multiply", ["bad//unit", "unit"]),
    ("rolling_average", ["month", "month"]), ("subtract", ["kg", "ton"]),
])
def test_incompatible_or_unproved_dimensions(op, units):
    inputs = [Quantity(10, unit) for unit in units]
    p = plan(f"{op} r1 r2")
    with pytest.raises(ValueError):
        evaluate(p, inputs)
    assert not equivalent(p, p, inputs)


def test_plans_are_closed_bounded_and_never_evaluate_text_or_literals():
    inputs = [Quantity(10, "item"), Quantity(5, "item")]
    for p in [plan("multiply r1 4"), plan("add r1 s2", "subtract s1 r2"), plan("divide r1 r1"),
              plan("add r1 r2", "add s1 r1"), plan("divide r1 r2", "subtract s1 s1")]:
        assert not equivalent(p, p, inputs)
    with pytest.raises(ValueError):
        evaluate(plan("divide r1 r2"), [inputs[0], Quantity(-1, "item")])


def test_cannot_smuggle_unused_figures_through_cancelling_or_repeated_factors():
    inputs = [Quantity(30, "£"), Quantity(7, "month")]
    for p in [plan("multiply r1 r2", "divide s1 r2"), plan("divide r1 r2", "multiply s1 r2")]:
        with pytest.raises(ValueError):
            evaluate(p, inputs)
        assert not equivalent(p, p, inputs)


def test_fractional_input_stays_exact_until_final_display():
    value = evaluate(plan("multiply r1 r2"), [Quantity(12, "unit"), Quantity(Fraction(1, 3), "fraction")])
    assert value == Quantity(4, "unit")
    assert equivalent(plan("change r1 r2"), plan("subtract r1 r2", "percentage s1 r2"),
                      [Quantity(95, "item"), Quantity(100, "item")])

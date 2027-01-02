from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.quantity_math import Quantity, evaluate, equivalent, equivalent_distribution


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


def test_shared_exclusion_must_survive_in_the_adjusted_base():
    inputs = [Quantity(n, "trip") for n in (220, 35, 20)]
    paired = ("subtract r1 r3", "subtract r2 r3", "subtract s1 s2")
    expanded = plan(*paired, "subtract r1 r3", "percentage s3 s4")
    compact = plan("subtract r1 r2", "subtract r1 r3", "percentage s1 s2")
    assert evaluate(expanded, inputs) == Quantity(Fraction(185, 2), "%")
    assert equivalent(compact, expanded, inputs)
    for p in (plan(*paired), plan(*paired, "percentage s3 r1"), plan(*paired, "divide s3 s2"),
              plan("subtract r1 r3", "subtract r2 r3", "add s1 s2", "divide s3 s1")):
        with pytest.raises(ValueError):
            evaluate(p, inputs)
    with pytest.raises(ValueError):
        evaluate(expanded, [*inputs[:2], Quantity(220, "trip")])


def test_average_of_opening_and_derived_closing_keeps_both_endpoints():
    inputs = [Quantity(n, "machine") for n in (300, 60, 20)]
    steps = ("add r1 r2", "subtract s1 r3")
    avg = plan(*steps, "average r1 s2")
    assert evaluate(avg, inputs) == Quantity(320, "machine")
    assert equivalent(avg, plan(*steps, "average s2 r1"), inputs)
    assert not equivalent(avg, plan(*steps, "average r2 s2"), inputs)
    with pytest.raises(ValueError):
        evaluate(plan(*steps, "add r1 s2"), inputs)


def test_fractional_input_stays_exact_until_final_display():
    value = evaluate(plan("multiply r1 r2"), [Quantity(12, "unit"), Quantity(Fraction(1, 3), "fraction")])
    assert value == Quantity(4, "unit")
    assert equivalent(plan("change r1 r2"), plan("subtract r1 r2", "percentage s1 r2"),
                      [Quantity(95, "item"), Quantity(100, "item")])


def test_distribution_of_a_composite_rate_over_a_signed_sum():
    values = [Quantity(9, "£"), Quantity(5, "£"), *(Quantity(i, "item") for i in (2, 4, 8, 7, 1, 3))]
    groups = ("add r1 r2", "add r3 r4", "divide s1 s2", "add r5 r6", "add r7 r8")
    grouped = plan(*groups, "subtract s4 s5", "multiply s3 s6")
    separate = plan(*groups, "multiply s4 s3", "multiply s3 s5", "subtract s6 s7")
    assert evaluate(grouped, values) == Quantity(Fraction(77, 3), "£")
    assert not equivalent(grouped, separate, values)
    assert equivalent_distribution(grouped, separate, values)
    assert equivalent_distribution(separate, grouped, values)


def test_equal_amounts_do_not_justify_swapping_sources_or_distributing_a_divisor():
    values = [Quantity(i, "number") for i in (0, 3, 3)]
    grouped = plan("subtract r2 r3", "multiply r1 s1")
    reversed_signs = plan("multiply r1 r2", "multiply r1 r3", "subtract s2 s1")
    whole = plan("add r2 r3", "divide r1 s1")
    split = plan("divide r1 r2", "divide r1 r3", "add s1 s2")
    for a, b in ((grouped, reversed_signs), (whole, split)):
        assert evaluate(a, values) == evaluate(b, values)
        assert not equivalent_distribution(a, b, values)


def test_distributed_weights_must_still_belong_to_the_same_sources():
    values = [Quantity(i, "number") for i in (5, 7, 4, 4, 1)]
    grouped = plan("add r3 r5", "multiply r1 s1", "multiply r2 r4", "add s2 s3")
    swapped = plan("multiply r1 r4", "multiply r1 r5", "multiply r2 r3", "add s1 s2 s3")
    assert evaluate(grouped, values) == evaluate(swapped, values)
    assert not equivalent_distribution(grouped, swapped, values)


def test_distribution_preserves_the_whole_divisor_its_domain_and_display_scale():
    grouped = plan("add r1 r2", "add r3 r4", "divide s1 s2")
    separate = plan("add r3 r4", "divide r1 s1", "divide r2 s1", "add s2 s3")
    percent = plan("add r1 r2", "add r3 r4", "percentage s1 s2")
    values = [Quantity(i, "number") for i in (0, 0, 3, 4)]
    assert equivalent_distribution(grouped, separate, values)
    assert not equivalent_distribution(percent, separate, values)
    for amount in (-3, -4):
        assert not equivalent_distribution(grouped, separate, [*values[:3], Quantity(amount, "number")])


@pytest.mark.parametrize("operation", ["add", "subtract"])
def test_distribution_rejects_hidden_duplicate_or_cancelling_monomials(operation):
    values = [Quantity(i, "number") for i in (1, 2, 3)]
    attempts = [
        plan("add r2 r3", "multiply r1 s1", "multiply r1 r2", f"{operation} s2 s3"),
        plan("multiply r1 r2", f"{operation} s1 r3", "divide s2 r2"),
        plan(f"{operation} r1 r2", "multiply s1 r1", "add s2 r3"),
    ]
    for attempt in attempts:
        evaluate(attempt, values)  # ordinary, unexpanded calculation is well-formed
        assert not equivalent_distribution(attempt, attempt, values)


@pytest.mark.parametrize("columns,allowed", [(8, True), (9, False)])
def test_distribution_counts_every_copy_of_a_source_against_the_expansion_limit(columns, allowed):
    values = [Quantity(1, "number")] * (8 + columns)
    first = "add " + " ".join(f"r{i}" for i in range(1, 9))
    second = " ".join(f"r{i}" for i in range(9, 9 + columns))
    grouped = plan(first, f"add {second}", "multiply s1 s2")
    partial = plan(first, "add " + second.partition(" ")[2], "multiply s1 s2", "multiply s1 r9", "add s3 s4")
    assert evaluate(grouped, values) == evaluate(partial, values)
    assert equivalent_distribution(grouped, partial, values) is allowed

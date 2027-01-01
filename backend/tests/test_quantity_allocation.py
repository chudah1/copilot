from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.quantity_math import Quantity, equivalent, equivalent_allocation, evaluate


def plan(*instructions):
    return Plan(steps=[Step(operation=op, inputs=args) for op, *args in
                       (line.split() for line in instructions)], outputs=[f"s{len(instructions)}"])


def test_signed_allocation_inside_a_change_is_source_equivalent():
    values = [Quantity(21, "£/year"), Quantity(3, "year"), Quantity(7, "£"),
              Quantity(4, "£"), Quantity(20, "£/year")]
    gross = plan("multiply r2 r1", "subtract s1 r3", "subtract s2 r4", "divide s3 r2", "change s4 r5")
    grouped = plan("add r4 r3", "divide s1 r2", "subtract r1 s2", "change s3 r5")
    separate = plan("divide r3 r2", "divide r4 r2", "subtract r1 s2", "subtract s3 s1", "change s4 r5")
    assert evaluate(gross, values) == Quantity(Fraction(-40, 3), "%")
    assert not equivalent(gross, grouped, values)
    for alternative in (grouped, separate):
        assert equivalent_allocation(gross, alternative, values)
        assert equivalent_allocation(alternative, gross, values)


def test_arbitrary_units_and_multiple_rates_can_share_one_allocation_base():
    values = [Quantity(4, "kg/crate"), Quantity(5, "crate"), Quantity(2, "kg/crate"), Quantity(3, "kg")]
    gross = plan("multiply r1 r2", "multiply r2 r3", "subtract s1 s2", "add s3 r4", "divide s4 r2")
    net = plan("divide r4 r2", "add r1 s1", "subtract s2 r3")
    assert equivalent_allocation(gross, net, values)


def test_same_values_never_license_switching_positive_and_negative_sources():
    values = [Quantity(5, "$/day"), Quantity(3, "day"), Quantity(6, "$"), Quantity(6, "$")]
    gross = plan("multiply r1 r2", "add s1 r3", "subtract s2 r4", "divide s3 r2")
    swapped = plan("subtract r4 r3", "divide s1 r2", "add r1 s2")
    assert evaluate(gross, values) == evaluate(swapped, values)
    assert not equivalent_allocation(gross, swapped, values)


@pytest.mark.parametrize("duration", [0, -1])
def test_invalid_divisor_is_not_an_algebraic_escape_hatch(duration):
    values = [Quantity(3, "kg/hour"), Quantity(duration, "hour"), Quantity(1, "kg")]
    gross = plan("multiply r1 r2", "subtract s1 r3", "divide s2 r2")
    net = plan("divide r3 r2", "subtract r1 s1")
    assert not equivalent_allocation(gross, net, values)


def test_divisor_cannot_disappear_even_if_it_is_used_elsewhere():
    values = [Quantity(10, "number"), Quantity(5, "number"), Quantity(3, "number")]
    cancelled = plan("multiply r1 r2", "multiply r3 r2", "subtract s1 s2", "divide s3 r2", "add s4 r2")
    omitted = plan("subtract r1 r3", "add s1 r2")
    assert evaluate(cancelled, values) == evaluate(omitted, values)
    assert not equivalent_allocation(cancelled, omitted, values)
    assert not equivalent_allocation(cancelled, cancelled, values)
    assert not equivalent_allocation(plan("subtract r1 r3"), omitted, values)
    assert not equivalent_allocation(plan("multiply r1 r2", "divide s1 r2", "add s2 r3"), omitted, values)


def test_a_residual_with_the_divisor_hidden_in_another_sum_is_not_independent():
    values = [Quantity(n, "number") for n in (9, 2, 4, 7, 5)]
    products = ("multiply r3 r2", "multiply r4 r2", "add s1 s2", "multiply s3 r5")
    gross = plan(*products, "multiply r1 r2", "add s5 s4", "divide s6 r2")
    net = plan(*products, "divide s4 r2", "add r1 s5")
    assert evaluate(gross, values) == evaluate(net, values)
    assert not equivalent_allocation(gross, net, values)


def test_no_repeated_terms_after_distribution_and_no_change_of_scale():
    values = [Quantity(10, "number"), Quantity(5, "number"), Quantity(3, "number")]
    repeated = plan("multiply r1 r2", "subtract s1 r3", "divide s2 r2", "subtract s3 r1")
    assert not equivalent_allocation(repeated, repeated, values)
    zero = [Quantity(1, "number"), Quantity(5, "number"), Quantity(5, "number")]
    ratio = plan("multiply r1 r2", "subtract s1 r3", "divide s2 r2")
    share = plan("multiply r1 r2", "subtract s1 r3", "percentage s2 r2")
    assert evaluate(ratio, zero).value == evaluate(share, zero).value
    assert not equivalent_allocation(ratio, share, zero)

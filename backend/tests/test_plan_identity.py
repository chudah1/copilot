import pytest

from app.services.calculation_engine import Plan, Step
from app.services.plan_identity import normalize_rates, same_expression


def plan(*rows, outputs=None):
    steps = [Step(operation=op, inputs=inputs) for op, *inputs in (row.split() for row in rows)]
    return Plan(steps=steps, outputs=outputs or [f"s{len(steps)}"])


@pytest.mark.parametrize("op", ["multiply", "add"])
def test_equivalent_trees_ignore_order_and_grouping_of_products_or_sums(op):
    left = plan(f"{op} r1 r2", f"{op} r3 s1", "subtract s2 r4")
    right = plan(f"{op} r3 r2", f"{op} r1 s1", "subtract s2 r4")
    assert same_expression(left, right, 4)
    assert not same_expression(left, plan(f"{op} r1 r4", f"{op} s1 r3", "subtract s2 r2"), 4)


def test_means_commute_but_do_not_associate():
    mean = plan("average r1 r2 r3")
    assert same_expression(mean, plan("average r2 r3 r1"), 3)
    assert not same_expression(mean, plan("average r2 r3", "average s1 r1"), 3)


@pytest.mark.parametrize("op", ["subtract", "divide", "percentage", "change", "points"])
def test_noncommutative_roles_cannot_swap_even_when_the_observed_values_might_match(op):
    assert not same_expression(plan(f"{op} r1 r2"), plan(f"{op} r2 r1"), 2)


def test_rate_normalization_requires_two_derived_rates_and_preserves_output_order():
    mixed = plan("divide r1 r2", "percentage r3 r4", "points s1 s2")
    scaled = plan("percentage r3 r4", "percentage r1 r2", "points s2 s1")
    assert same_expression(mixed, scaled, 4)
    assert normalize_rates(mixed).steps[0].operation == "percentage"
    assert mixed.steps[0].operation == "divide"
    assert not same_expression(plan("divide r1 r2"), plan("percentage r1 r2"), 2)
    unknown = plan("divide r1 r2", "points s1 r3")
    assert normalize_rates(unknown) == unknown
    shared = plan("divide r1 r2", "divide r3 r4", "points s1 s2", outputs=["s1", "s3"])
    assert normalize_rates(shared).steps[0].operation == "divide"
    left = plan("divide r1 r2", "divide r3 r4", outputs=["s1", "s2"])
    right = plan("divide r1 r2", "divide r3 r4", outputs=["s2", "s1"])
    assert not same_expression(left, right, 4)


def test_shared_readings_keep_their_multiplicity_and_weight_pairings():
    mean = plan("multiply r1 r3", "multiply r2 r4", "add s1 s2", "add r3 r4", "divide s3 s4")
    equivalent = plan("add r4 r3", "multiply r4 r2", "multiply r3 r1", "add s2 s3", "divide s4 s1")
    swapped = plan("multiply r1 r4", "multiply r2 r3", "add s1 s2", "add r3 r4", "divide s3 s4")
    assert same_expression(mean, equivalent, 4)
    assert not same_expression(mean, swapped, 4)


def test_signed_grouping_is_shared_by_expression_and_duplicate_checks():
    left = plan("add r2 r3", "subtract r1 s1", "multiply s2 r4")
    right = plan("subtract r1 r2", "subtract s1 r3", "multiply r4 s2")
    assert same_expression(left, right, 4)
    assert not same_expression(left, plan("subtract r2 r3", "subtract r1 s1", "multiply s2 r4"), 4)
    both = plan("add r2 r3", "subtract r1 s1", "multiply s2 r4",
                "subtract r1 r2", "subtract s4 r3", "multiply r4 s5", "add s3 s6")
    assert not same_expression(both, both, 4)


def test_matching_repeated_factors_are_not_independent_proof():
    left = plan("multiply r1 r2", "multiply s1 r2")
    right = plan("multiply r2 r1", "multiply r2 s1")
    assert not same_expression(left, right, 2)


@pytest.mark.parametrize("bad", [
    plan("add r1 2"), plan("add r1 r1"), plan("add r1 s1"), plan("add r1 s2", "add r2 s1"),
    plan("subtract r1 r2 r3"), plan("add r1 r2"), plan("add r1 r2", outputs=["r3"]),
    plan("add r1 r2", "add r3 s1", outputs=["s2", "s2"]),
])
def test_identical_invalid_graphs_are_not_proof(bad):
    assert not same_expression(bad, bad, 3)


def test_equivalence_requires_a_bounded_graph_even_for_identical_expressions():
    chain = plan("add r1 r2", *(f"add s{i} r{i+2}" for i in range(1, 25)))
    assert not same_expression(chain, chain, 26)
    assert not same_expression(plan("add r1 r2"), plan("add r1 r2"), 33)

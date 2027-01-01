import pytest

from app.services.calculation_contract import compile_expression
from app.services.calculation_rules import references
from app.services.figure_catalog import figures
from app.services.relative_change import validate_absolute_periods, validate_change


TOP = "Quarterly receipts rose to $180 from $100 a year earlier."
BASE = "Item sales rose from 20 to 30."
FORMULA = "change(divide(f1,f4),divide(f2,f3))"
DEFINITION = "Year-over-year change in quarterly receipts per item."


def check(expr=FORMULA, prior=("f2", "f3"), report=TOP + " " + BASE, definition=DEFINITION):
    facts = references(fact=report)
    validate_change(compile_expression(expr, "%"), set(prior), references(must=definition),
                    facts, figures(facts, "f"))


def test_period_and_role_binding_are_independent_of_amounts_and_fact_order():
    check()
    check(report=TOP.replace("$180", "$65") + " " + BASE.replace("30", "15"))
    check("change(divide(f4,f1),divide(f3,f2))", ("f2", "f3"),
          "Monthly visits fell to 70 from 90 a year earlier. "
          "Advertising costs climbed from £3 million to £4 million over the same period.",
          "Year-on-year change in monthly advertising costs per visit.")


@pytest.mark.parametrize("expr,prior", [
    ("change(divide(f2,f3),divide(f1,f4))", ("f1", "f4")),
    ("change(divide(f4,f1),divide(f3,f2))", ("f2", "f3")),
    ("change(divide(f1,f3),divide(f2,f4))", ("f2", "f4")),
    ("change(multiply(f1,f4),multiply(f2,f3))", ("f2", "f3")),
    ("change(f1,f2)", ("f2",)), ("change(f3,f4)", ("f4",)),
    (FORMULA, ("f2",)),
])
def test_consensus_cannot_replace_source_evidence(expr, prior):
    with pytest.raises(ValueError):
        check(expr, prior)


@pytest.mark.parametrize("report", [
    TOP.replace("a year earlier", "the preceding quarter") + " " + BASE + " Its office moved last year.",
    TOP.replace("a year earlier", "") + " " + BASE + " Its office moved last year.",
    TOP + " " + BASE.replace("30.", "30 last quarter."),
    TOP + " " + BASE.replace("30.", "30 this month."),
    TOP + " " + BASE.replace("Item", "Annual item"),
    TOP + " " + BASE.replace("Item", "Last quarter item"),
    TOP.replace("$100", "100") + " " + BASE.replace("30", "$30"),
    TOP + " " + BASE.replace("20 to 30", "$20 to $30"),
    TOP + " " + BASE.replace("Item sales", "Overseas item sales"),
    TOP + " " + BASE.replace("Item sales", "Units manufactured"),
    TOP.replace("receipts", "operating loss") + " " + BASE,
    TOP.replace("a year earlier", "this quarter") + " " + BASE,
    TOP + " " + BASE + " The report corrected 3 shipments.",
])
def test_mixed_or_unproved_windows_and_populations_abstain(report):
    with pytest.raises(ValueError):
        check(report=report)


def test_single_series_still_needs_a_proven_direction_and_subject():
    definition = "Year-over-year change in quarterly visits."
    report = "Quarterly visits fell from 600 last year to 400 this quarter."
    check("change(f2,f1)", ("f1",), report, definition)
    with pytest.raises(ValueError):
        check("change(f1,f2)", ("f2",), report, definition)
    with pytest.raises(ValueError):
        check("change(f2,f1)", ("f1",), report.replace("visits", "losses"), definition)


SHARED = ("Q2 price was £24 per box versus £19 in Q2 last year. "
          "On the same basis costs were £16 per box, up from £12. Dispatches increased 5%.")
SEPARATE = ("This quarter price was £24 and cost was £16. "
            "In the same quarter last year price was £19 and cost was £12.")


def absolute(report, prior, expr="subtract(subtract(f2,f4),subtract(f1,f3))"):
    facts = references(fact=report)
    validate_absolute_periods(compile_expression(expr, "£"), set(prior), facts, figures(facts, "f"))


def test_absolute_changes_bind_per_fact_comparisons_and_complete_period_headings():
    absolute(SHARED, ("f2", "f4"))
    absolute(SEPARATE, ("f3", "f4"), "subtract(subtract(f3,f4),subtract(f1,f2))")
    absolute("In the same quarter last year fees were £13. This quarter fees were £12.",
             ("f1",), "subtract(f1,f2)")


@pytest.mark.parametrize("report,prior", [
    (SHARED, ("f1", "f3")), (SHARED, ("f1", "f4")), (SEPARATE, ("f1", "f2")),
    (SHARED.replace("Q2 last year", "Q1 last year"), ("f2", "f4")),
    (SHARED.replace("On the same basis", "On a different basis"), ("f2", "f4")),
    (SHARED.replace("last year", "") + " The business relocated last year.", ("f2", "f4")),
    (SHARED.replace("same basis", "same basis last quarter"), ("f2", "f4")),
    (SEPARATE.replace("This quarter", "Last year"), ("f3", "f4")),
    (SEPARATE.replace("This quarter", "This month"), ("f3", "f4")),
])
def test_absolute_changes_cannot_reverse_or_mix_prior_labels(report, prior):
    with pytest.raises(ValueError):
        absolute(report, prior)


def test_a_reader_cannot_exclude_only_one_component_from_both_periods():
    with pytest.raises(ValueError):
        absolute(SEPARATE, ("f3",), "subtract(f3,f1)")
    with pytest.raises(ValueError):
        absolute(SHARED, ("f2",), "subtract(f2,f1)")

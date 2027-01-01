import pytest

from app.services.calculation_contract import _paired_rates, compile_expression
from app.services.calculation_rules import condition_references, references
from app.services.contract_terms import terms
from app.services.figure_catalog import figures
from app.services.replacement_cost import replacement_baseline, validate_replacement


REPORT = "The original loan was £900 at 2% with two new loans: £300 at 3% and £600 at 4%."
PAIRS = (("f1", "f2"), ("f4", "f5"), ("f6", "f7"))


def baseline(report=REPORT, adjustment="excluding fees"):
    conditions = ("", f"Compare annual interest on replacement loans against the original loan, {adjustment}.",
                  "I sell if replacement adds over £25 to annual interest.")
    written = condition_references(conditions)
    facts = references(fact=report)
    catalog = figures(facts, "f")
    rule = terms(conditions, written, figures(written, "c"))
    assert rule
    return replacement_baseline(written, facts, catalog, rule, _paired_rates(facts, catalog))


def test_replacement_is_exactly_new_products_minus_original_product():
    assert baseline() == PAIRS[0]
    validate_replacement(compile_expression(
        "subtract(add(multiply(f7,f6),multiply(f4,f5)),multiply(f1,f2))", "£"), PAIRS)
    with pytest.raises(ValueError):
        validate_replacement(compile_expression(
            "subtract(add(multiply(f4,f5),multiply(f6,f7),f4),multiply(f1,f2))", "£"), PAIRS)


@pytest.mark.parametrize("adjustment", ["excluding fees", "ignoring fees", "without fees", "less fees"])
def test_an_explicitly_ignored_charge_is_not_an_operand(adjustment):
    assert baseline(REPORT + " Closing fees were £12.", adjustment) == PAIRS[0]


@pytest.mark.parametrize("adjustment, extra", [
    ("net of discounts", "The new terms include a £6 annual discount."),
    ("including fees", "Annual fees were £12."),
    ("excluding fees", "Fees were £12 and the annual discount was £6."),
    ("ignoring fees", "Discounts totalled £20 before fees."),
    ("ignoring fees", "Closing fees were £12. A separate payment was £2."),
    ("ignoring fees", "The annual rebate was 2%."),
    ("excluding closing fees", "Annual fees were £12."),
    ("without fees", "Another two instalments are due."),
    ("excluding fees", "Income after fees was £12."),
    ("ignoring fees", "Rebates and fees were £12."),
])
def test_silently_omitting_another_financial_input_is_not_permitted(adjustment, extra):
    with pytest.raises(ValueError):
        baseline(REPORT + " " + extra, adjustment)


@pytest.mark.parametrize("expression", [
    "subtract(multiply(f1,f2),add(multiply(f4,f5),multiply(f6,f7)))",
    "subtract(add(multiply(f4,f7),multiply(f6,f5)),multiply(f1,f2))",
    "subtract(multiply(f4,f5),multiply(f1,f2))",
    "subtract(add(multiply(f4,f5),multiply(f4,f5)),multiply(f1,f2))",
    "subtract(add(multiply(f4,f5),multiply(f6,f7)),add(multiply(f1,f2),f1))",
    "subtract(average(multiply(f4,f5),multiply(f6,f7)),multiply(f1,f2))",
])
def test_only_the_confirmed_pairs_can_contribute_to_the_delta(expression):
    with pytest.raises(ValueError):
        validate_replacement(compile_expression(expression, "£"), PAIRS)

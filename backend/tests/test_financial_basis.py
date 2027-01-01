from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import pytest

from app.services.calculation_engine import Amount, Plan, Step, execute
from app.services.financial_basis import has_scaled_basis, scaled_basis, verify_basis_sources
from app.services.plan_predicate import Predicate


def case(basis="£1 thousand", threshold="£3 per thousand", unit="£"):
    condition = f"I sell when the charge falls below {threshold}."
    text = f"I measure net fees per {basis} of principal. {condition}"
    rule = Predicate(condition, "<", Decimal(3), unit, threshold, "level", "quarter", 1, text)
    plan = Plan(steps=[Step(operation="subtract", inputs=["r1", "r2"]),
                       Step(operation="divide", inputs=["s1", "r3"])], outputs=["s2"])
    values = execute(plan, [Amount(Fraction(n), unit, 1) for n in (52, 5, 18_000)])
    return rule, plan, values


@pytest.mark.parametrize("currency,basis,limit,scale", [
    ("£", "£1 thousand", "£3 per thousand", 1000),
    ("$", "$1 million", "$3 per $1 million", 10**6),
    ("€", "€1bn", "€3 per billion", 10**9),
    ("£", "£1,000", "£3 per £1k", 1000),
    ("€", "€100", "€3 per €100", 100),
])
def test_denominator_is_a_written_scale_not_an_invented_reading(currency, basis, limit, scale):
    rule, plan, values = case(basis, limit, currency)
    assert has_scaled_basis(rule.text)
    assert scaled_basis(rule, plan, values) == scale
    assert scaled_basis(replace(rule, threshold=limit.split()[0]), plan, values) == scale
    assert values["s2"].value == Fraction(47, 18_000)


def test_a_single_explicit_money_denominator_in_the_exit_is_sufficient():
    rule, plan, values = case(threshold="£3 per £1 thousand")
    assert scaled_basis(replace(rule, text=rule.condition), plan, values) == 1000


def sources(threshold="£3 per thousand"):
    rule, _, _ = case(threshold=threshold)
    cited = {"must1": rule.text.removesuffix(rule.condition).strip(), "break1": rule.condition}
    facts = {"fact1": "Fees were £52.", "fact2": "Refunds were £5.", "fact3": "Principal was £18,000."}
    return cited, facts, rule


@pytest.mark.parametrize("threshold", ["£3 per thousand", "£3 per £1 thousand of the principal"])
def test_cited_matching_scales_and_totals_are_allowed(threshold):
    cited, facts, rule = sources(threshold)
    verify_basis_sources(cited, facts, rule)
    # Joining form fields does not add punctuation between them.
    cited["must1"] = cited["must1"].rstrip(".")
    verify_basis_sources(cited, facts, replace(rule, text=" ".join(cited.values())))


@pytest.mark.parametrize("source", [
    "Fees were £52 per million.", "Fees per transaction were £52.", "Fees were £52 each.",
    "Fees were £52 apiece.", "Each loan produced £52 in fees.", "Fees were £52 an account.",
    "Fees were £52/transaction.", "Principal per loan was £18,000.",
])
def test_a_price_cannot_be_scaled_again_as_if_it_were_a_total(source):
    cited, facts, rule = sources()
    facts["fact3" if "Principal" in source else "fact1"] = source
    with pytest.raises(ValueError):
        verify_basis_sources(cited, facts, rule)


def test_same_currency_and_scale_do_not_make_different_denominators_equivalent():
    cited, facts, rule = sources("£3 per £1 thousand of revenue")
    with pytest.raises(ValueError):
        verify_basis_sources(cited, facts, rule)


@pytest.mark.parametrize("missing", ["must1", "break1"])
def test_the_scale_and_the_limit_must_both_be_cited(missing):
    cited, facts, rule = sources()
    cited["why1"] = cited.pop(missing)
    with pytest.raises(ValueError):
        verify_basis_sources(cited, facts, rule)


@pytest.mark.parametrize("text", ["fees per ¥1,000", "fees per USD 1 million", "fees per one thousand units",
                                  "fees per €0", "fees per -1,000", "fees per trillion"])
def test_unsupported_scales_still_require_verification(text):
    rule, plan, values = case()
    assert has_scaled_basis(text)
    with pytest.raises(ValueError):
        scaled_basis(replace(rule, text=text), plan, values)


@pytest.mark.parametrize("before", ["− ", "- ", "negative ", "minus ", "( "])
def test_signs_before_a_short_model_quote_cannot_change_the_limit(before):
    rule, plan, values = case()
    with pytest.raises(ValueError):
        scaled_basis(replace(rule, text=rule.text.replace("£3", before + "£3")), plan, values)


@pytest.mark.parametrize("text", ["Fees per account", "Days per year", "Quarterly net margin",
                                  "Cash of £1 million less a fee of £3 per booking"])
def test_ordinary_unit_rates_do_not_claim_a_scale(text):
    rule, plan, values = case()
    assert not has_scaled_basis(text)
    assert scaled_basis(replace(rule, text=text, condition=text, threshold="£3"), plan, values) is None


@pytest.mark.parametrize("basis,limit", [
    ("€1 thousand", "£3 per thousand"), ("£1 thousand", "$3 per thousand"),
    ("£1 million", "£3 per thousand"), ("£1 thousand", "£3 per million"),
    ("£1 thousand", "£3 per €1 thousand"), ("thousand", "£3 per thousand"),
    ("£1 thousand", "£3 per thousand customers"), ("£1 thousand", "£3 per account"),
    ("£1 thousand", "£3"), ("£1 thousand", "£3 per thousand or per billion"),
    ("£1 thousand", "−£3 per thousand"), ("£1 thousand", "£-3 per thousand"),
    ("£1 thousand", "£3.05 per thousand"), ("£1 thousand", "3 per thousand"),
    ("£1 thousand", "£3% per thousand"), ("£1 thousand", "£3 per +£1 thousand"),
    ("£-1 thousand", "£3 per thousand"), ("-£1 thousand", "£3 per thousand"),
    ("£1 trillion", "£3 per trillion"), ("£1k%", "£3 per thousand"),
    ("£1e3", "£3 per thousand"), ("£0", "£3 per £0"), ("£1,00", "£3 per £100"),
    ("£1 million billion", "£3 per million"), ("£1 thousand", "£3 per thousandth"),
])
def test_ambiguous_unanchored_and_conflicting_scales_are_not_raw_ratios(basis, limit):
    rule, plan, values = case(basis, limit)
    assert has_scaled_basis(rule.text)
    with pytest.raises(ValueError):
        scaled_basis(rule, plan, values)


@pytest.mark.parametrize("problem", ["numerator", "denominator", "different_currency", "zero", "change",
                                     "mismatched_periods", "not_ratio", "not_output", "missing", "uncited"])
def test_scale_requires_a_same_currency_amount_over_a_positive_amount(problem):
    rule, plan, values = case()
    if problem == "numerator":
        values["s1"] = replace(values["s1"], unit="number")
    elif problem == "denominator":
        values["r3"] = replace(values["r3"], unit="number")
    elif problem == "different_currency":
        values["r3"] = replace(values["r3"], unit="€")
    elif problem == "zero":
        values["r3"] = replace(values["r3"], value=Fraction())
    elif problem == "change":
        rule = replace(rule, kind="decrease")
    elif problem == "mismatched_periods":
        values["r3"] = replace(values["r3"], period=2)
    elif problem == "not_ratio":
        plan.steps[-1].operation = "percentage"
    elif problem == "not_output":
        plan.outputs = ["s1"]
    elif problem == "missing":
        del values["r3"]
    elif problem == "uncited":
        rule = replace(rule, threshold="£3 per £1 thousand")
    with pytest.raises(ValueError):
        scaled_basis(rule, plan, values)

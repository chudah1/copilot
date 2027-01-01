from fractions import Fraction

import pytest

from app.services.calculation_rules import condition_references
from app.services.contract_terms import Terms, terms
from app.services.figure_catalog import figures


def compile_rule(stop, must="Track annual yield."):
    conditions = ("I expect steady income.", must, stop)
    sources = {k: v for k, v in condition_references(conditions).items() if not k.startswith("why")}
    return terms(conditions, sources, figures(sources, "c"))


def test_compiles_the_exit_limit_not_the_scalar_or_reporting_window():
    result = compile_rule("One quarter above 125 basis points and I exit.",
                          "Multiply by four, then divide by average assets.")
    assert result == Terms("c3", ">", "level", "125 basis points", "%", Fraction(5, 4),
                           None, ("c1",), "quarter")


@pytest.mark.parametrize("stop, quote, unit, label, value, kind, op", [
    ("I'd exit if churn exceeded two fifths of customers.", "two fifths", "%", None, 40, "level", ">"),
    ("I sell if share is below 1/3.", "1/3", "%", None, Fraction(100, 3), "level", "<"),
    ("I walk away if cost rises above £7 per mile.", "£7 per mile", "£/mile", "per mile", 7, "level", ">"),
    ("A contraction of more than €2 a unit ends it for me.", "€2 a unit", "€/unit", "per unit", 2, "decrease", ">"),
    ("I sell if cover falls to less than 2 times.", "2 times", "number", "times", 2, "level", "<"),
    ("I exit if share falls by at least 50 bps.", "50 bps", "points", None, Fraction(1, 2), "decrease", ">="),
    ("I exit if costs increase by 6% or more.", "6%", "%", None, 6, "increase", ">="),
])
def test_units_and_change_are_from_the_written_limit(stop, quote, unit, label, value, kind, op):
    assert compile_rule(stop) == Terms("c1", op, kind, quote, unit, value, label, (), "year")


def test_runway_is_a_duration_not_a_sequence_or_free_conversion_factor():
    rule = compile_rule("I sell if the buffer drops below nine months.",
                        "Divide quarterly spend by three for the monthly average.")
    assert rule == Terms("c2", "<", "level", "nine months", "month", 9, "months", (), "quarter")


@pytest.mark.parametrize("stop", [
    "I might sell if yield is below 2%.",
    "I would not sell if yield is below 2%.",
    "I exit if they expect yield below 2%.",
    "I exit if forecast yield is below 2%.",
    "I'll review if yield falls below 2%.",
    "I could sell if yield is under 2%.",
    "I sell only if yield is below 2%.",
    "I sell if yield is below 2% and costs rise.",
    "I sell if yield is below 2% or revenue is weak.",
    "I sell if yield is below 2% for two years.",
    "I sell if yield is below 2% in Q3.",
    "I sell below 2% in 2027.",
    "I sell below 2% or more.",
    "I sell below 2% of last year's yield.",
    "I sell below 2%. Only with confirmation.",
    "Sell if yield is below 2% unless profits grow.",
    "I sell if yield is above 9% or below 2%.",
])
def test_does_not_turn_a_partial_or_tentative_condition_into_an_exit(stop):
    assert compile_rule(stop) is None


def test_metric_words_are_not_directions_and_measurement_periods_are_not_free_scalars():
    rule = compile_rule("I exit if price gains cover less than 75% of costs.",
                        "Measure annual coverage.")
    assert rule.kind == "level"
    assert compile_rule("I exit below 4%.", "Monthly margin must be above 9%.") is None
    assert compile_rule("I exit below 4%.", "Use two consecutive quarters of margin.") is None
    assert compile_rule("I exit below 4% for seven quarters.", "Use quarterly margin.") is None
    assert compile_rule("I exit below 4%, assuming profits rise.") is None
    assert compile_rule("I exit above 12 weeks at year end.").unit == "week"


@pytest.mark.parametrize("stop, operator, quote, unit", [
    ("A reading over 6% would make me leave.", ">", "6%", "%"),
    ("I'd walk if defects exceeded 9%.", ">", "9%", "%"),
    ("I'd get out if that reading went over 8%.", ">", "8%", "%"),
    ("I would exit if the average delay topped 8 days.", ">", "8 days", "day"),
    ("I exit if yield falls short of 3%.", "<", "3%", "%"),
    ("If that exceeds 6% of project value, I'm out.", ">", "6%", "%"),
])
def test_one_decisive_action_with_a_literal_comparison(stop, operator, quote, unit):
    rule = compile_rule(stop, "Use annual costs divided by original project value.")
    assert rule and (rule.operator, rule.threshold, rule.unit) == (operator, quote, unit)


@pytest.mark.parametrize("stop", [
    "I walk the floor if yield is below 3%.",
    "I get out the data if yield is below 3%.",
    "A reading over 6% could make me leave.",
    "I would exit if managers project yield below 3%.",
    "I walk away if yield is projected below 3%.",
])
def test_action_or_project_word_alone_is_not_a_decisive_fact(stop):
    assert compile_rule(stop) is None


def test_count_label_must_match_the_definition_and_stay_literal():
    rule = compile_rule("I exit if deliveries fell short of 8,500 parcels in a year.",
                        "Count annual parcels delivered to households.")
    assert (rule.operator, rule.unit, rule.label, rule.threshold) == ("<", "number", "parcels", "8,500 parcels")


def test_one_explicit_window_is_not_a_sequence_of_failed_tests():
    rule = compile_rule("I sell below 20% in those 45 days.",
                        "Track the take rate in the first 45 days following launch.")
    assert rule and (rule.threshold, rule.unit, rule.cadence) == ("20%", "%", "other")
    for must in ("Track the rate in any 45 days.", "Track the rate in the first 30 days.",
                 "Use the first 45 weeks.", "Use a rolling 45-day period."):
        assert compile_rule("I sell below 20% in those 45 days.", must) is None


def test_subunit_quotes_remain_verbatim_and_use_the_catalog_currency():
    conditions = ("", "Compare quarterly service costs.", "A quarter above 28 cents would make me sell.")
    sources = condition_references(conditions)
    assert terms(conditions, sources, figures(sources, "c", currency="$")) == Terms(
        "c1", ">", "level", "28 cents", "$", Fraction(28, 100), None, (), "quarter",
    )


def test_rank_and_empty_window_are_not_measurable_thresholds():
    assert compile_rule("I would sell if yield left the top 10%.") is None
    assert compile_rule("I sell below 5% in those 0 days.", "Track yield for the first 0 days.") is None

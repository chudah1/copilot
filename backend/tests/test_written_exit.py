"""Exercise the same rule on freshly saved cases and old snapshots."""
from fractions import Fraction
import json

import pytest

from app.services import calculation_rules as rules
from app.services import contract_terms
from app.services.figure_catalog import figures


def test_contract_reads_the_same_limit_and_permitted_factors(monkeypatch):
    conditions = ("", "Multiply by four, then divide by average assets.",
                  "One quarter above 125 basis points and I exit.")
    sources = rules.condition_references(conditions)
    catalog = figures(sources, "c")
    expected = contract_terms.terms(conditions, sources, catalog)
    context = dict(conditions=conditions, calculation_rules=rules.compile_rules(conditions))
    assert expected and expected.factors and expected.unit == "%"
    monkeypatch.setattr(contract_terms, "terms", lambda *_: pytest.fail("reinterpreted a saved limit"))
    assert rules.compiled_terms(context, sources, catalog) == expected
    assert rules.compiled_terms(context, {"break1": conditions[2]}, catalog) is None
    assert rules.compiled_terms(context, sources, {}) is None


def test_currency_dependent_minor_units_are_not_guessed_at_save():
    conditions = ("", "Compare quarterly service costs.", "A quarter above 25 cents would make me sell.")
    context = dict(conditions=conditions, calculation_rules=rules.compile_rules(conditions))
    sources = rules.condition_references(conditions)
    assert rules.compiled_exit(context) is None
    assert rules.compiled_terms(context, sources, figures(sources, "c", currency="$")).value == Fraction(1, 4)


def test_no_reinterpretation_of_unsupported_saved_exit(monkeypatch):
    conditions = ("", "Track profit per delivery.", "I might sell below $7 per delivery.")
    context = dict(conditions=conditions, calculation_rules=rules.compile_rules(conditions))
    sources = rules.condition_references(conditions)
    monkeypatch.setattr(contract_terms, "terms", lambda *_: pytest.fail("reinterpreted a tentative exit"))
    assert rules.compiled_terms(context, sources, figures(sources, "c")) is None


def test_stored_exit_uses_the_written_case_only_and_recompiles_stale_rules(monkeypatch):
    conditions = ("Durable business.", "Track annual net fee yield, excluding tax.",
                  "I sell if yield drops by more than 15 basis points.")
    stored = json.loads(json.dumps(rules.compile_rules(conditions)))
    context = dict(conditions=conditions, calculation_rules=stored)
    with monkeypatch.context() as patch:
        patch.setattr(rules, "_compile_exit", lambda *_: pytest.fail("re-read an unchanged case"))
        rule = rules.compiled_exit(context)
    assert rule.condition_id == "break1" and rule.condition == conditions[2]
    assert rule.action == "exit" and rule.definition == conditions[1]
    assert (rule.operator, rule.kind, rule.unit, rule.value, rule.cadence) == (
        ">", "decrease", "points", Fraction(15, 100), "year",
    )
    assert rules.compiled_exit(dict(conditions=conditions)) == rule
    stored["exit"]["operator"] = "<"
    assert rules.compiled_exit(context) == rule
    context["conditions"] = (*conditions[:2], "Review if yield falls below 15%.")
    assert rules.compiled_exit(context) is None


@pytest.mark.parametrize("stop,kind,unit,value", [
    ("A decline of over 7% in the rate would change my mind.", "decrease", "%", 7),
    ("I sell on a decline of strictly more than 7% in the rate.", "decrease", "%", 7),
    ("I sell if the rate declines year on year by more than 7%.", "decrease", "%", 7),
    ("I sell if the rate rose quarter-over-quarter by more than 7%.", "increase", "%", 7),
    ("I sell if the rate falls YoY below 7%.", "level", "%", 7),
    ("I sell if the rate falls below 7%.", "level", "%", 7),
    ("I sell if the rate falls by more than 7 percentage points.", "decrease", "points", 7),
    ("I sell if the rate exceeds 700 basis points.", "level", "%", 7),
    ("An increase of at least 7% in this rate is my exit point.", "increase", "%", 7),
])
def test_kind_comes_from_the_comparison_not_the_unit(stop, kind, unit, value):
    conditions = ("", "Track the annual rate.", stop)
    snapshot = rules.compile_rules(conditions)
    rule = rules.compiled_exit(dict(conditions=conditions, calculation_rules=snapshot))
    assert (rule.kind, rule.unit, rule.value) == (kind, unit, value)
    if "break1" in snapshot["rules"]:
        assert snapshot["rules"]["break1"]["direction"] == {"level": 0, "decrease": -1, "increase": 1}[kind]


@pytest.mark.parametrize("definition,stop,basis", [
    ("Only count completed deliveries, not returns.", "I sell below $5 per completed delivery.",
     "per completed delivery"),
    ("Track net income per new account.", "I sell if income per new account falls below £30 "
     "after excluding bonuses and refunds.", "per new account"),
    ("I want no more than 2 square feet per pallet.", "I exit if that figure exceeds "
     "3 square feet per pallet.", "square feet per pallet"),
])
def test_written_scope_and_denominator_survive_compilation(definition, stop, basis):
    rule = rules.compiled_exit(dict(conditions=("", definition, stop)))
    assert rule.label == basis
    assert rule.definition == definition and rule.condition == stop


@pytest.mark.parametrize("stop", [
    "I might sell below 3%.", "I wouldn't exit below 3%.", "I exit above 5% or below 3%.",
    "I sell below 3% after two consecutive quarters.", "I exit if yield drops below 3% and churn rises.",
    "I sell if margin falls below 3% for two half-years.",
    "I sell below 3%. Only if growth also stalls.", "I sell below 3% in Q2.",
    "I sell if forecast yield is below 3%.", "I sell below 3% unless costs decline.",
    "I'll review if yield drops below 3%.", "I sell if the yield is below 3% and expenses rise.",
])
def test_no_single_decisive_exit(stop):
    assert rules.compiled_exit(dict(conditions=("", "Monitor yield.", stop))) is None


def test_excluded_population_is_part_of_the_measure_not_a_negated_exit():
    definition = "Use revenue per item shipped, not the number ordered."
    stop = "I will sell if this figure drops by more than 9% year on year."
    rule = rules.compiled_exit(dict(conditions=("", definition, stop)))
    assert rule.comparison == "relative_change" and rule.definition == definition
    assert rules.compiled_exit(dict(conditions=("", definition, stop.replace("will sell", "will not sell")))) is None

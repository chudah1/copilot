from decimal import Decimal

import pytest

from app.services.alert_measurements import Measurement
from app.services.calculation_exit import bind_exit


def _bind(stop, *, target=None, extra=None, cited=None, **changes):
    conditions = {"break1": stop, **(extra or {})}
    if target:
        conditions["must1"] = target
    fields = dict(condition_id="must1" if target else "break1", metric="service fees",
                  threshold="$75", operator=">=" if target else "<", kind="level",
                  count=1, cadence="quarter", calculation="ratio", readings=[])
    return bind_exit(Measurement(**(fields | changes)), conditions,
                     conditions if cited is None else {k: conditions[k] for k in cited})


_TARGET = "Quarterly service fees must be at least $75 per account."
_EXIT = "I sell if quarterly service fees fall below $75 per account."


def test_linked_exit_is_grounded_in_a_single_cited_target():
    stop = "A quarter below that amount ends my case."
    rule = _bind(stop, target=_TARGET)
    assert (rule.operator, rule.limit, rule.unit, rule.kind) == ("<", 75, "$", "level")
    assert rule.condition == stop and rule.threshold == "$75" and _TARGET in rule.text


def test_metric_definition_and_narrative_instructions_can_be_separate_sentences():
    rule = _bind("A single quarter under $75 ends my case.", target="I need at least $75.",
                 extra={"must2": "I measure service fees per active account each quarter.",
                        "break2": "Exclude dormant accounts and do not include taxes."})
    assert rule.operator == "<" and "Exclude dormant" in rule.text


def test_definition_can_ground_an_explicit_pointer_without_a_numeric_target():
    rule = _bind("Below four times on that basis, I'm out.",
                 extra={"must1": "I divide service fees by operating costs at fiscal year-end."},
                 threshold="four times", cadence="year")
    assert (rule.operator, rule.limit, rule.unit) == ("<", 4, "number")


def test_written_change_takes_direction_and_units_from_the_exit():
    rule = _bind("I sell on a drop of more than 125 basis points in the quarterly retention rate.",
                 metric="retention rate", threshold="125 basis points", operator=">", kind="decrease")
    assert (rule.limit, rule.unit, rule.kind) == (Decimal("1.25"), "points", "decrease")


def test_a_rate_in_basis_points_is_scaled_once_even_if_the_proposed_method_changes():
    for method in ("ratio", "direct"):
        rule = _bind("I sell if the quarterly service fee rate is above that ceiling.",
                     target="The quarterly service fee rate must be at most 25 basis points of cost.",
                     metric="service fee rate", threshold="25 basis points", operator="<=", calculation=method)
        assert (rule.operator, rule.limit, rule.unit) == (">", Decimal("0.25"), "%")


def test_equal_numbers_do_not_make_unrelated_quotes_interchangeable():
    with pytest.raises(ValueError):
        _bind("I sell if quarterly output from 75 plants is below 75 tonnes.",
              metric="output", threshold="75 plants")


def test_an_ambiguous_currency_percentage_is_not_a_unit():
    with pytest.raises(ValueError):
        _bind("I sell if quarterly service fees are below $75%.", threshold="75%")


def test_waived_contingencies_cannot_supply_the_subject():
    with pytest.raises(ValueError):
        _bind("I sell if quarterly refunds are below $75, regardless of service fees.")


def test_a_waiver_is_allowed_but_cannot_hide_an_extra_obligation():
    stop = "I sell if quarterly service fees fall below $75, even if a competitor hasn't opened."
    assert _bind(stop).limit == 75
    with pytest.raises(ValueError):
        _bind(stop[:-1] + ", but only if demand declines.")


@pytest.mark.parametrize("base", ["last year's figure", "the previous quarter", "its prior value"])
def test_relative_percentage_cannot_be_used_as_an_absolute_margin(base):
    with pytest.raises(ValueError):
        _bind(f"I sell if operating margin falls below 30% of {base}.",
              metric="operating margin", threshold="30%")


def test_a_physical_reference_must_link_to_the_quoted_unit():
    options = dict(target="Quarterly production must be at least 75 watts.",
                   metric="production", threshold="75 watts")
    assert _bind("I sell below that wattage.", **options).limit == 75
    with pytest.raises(ValueError):
        _bind("I sell below that volume.", **options)


def test_an_explicit_deduction_can_ground_a_net_reference_but_a_comparator_cannot():
    stop = "I sell if that net average comes in below $75 each quarter."
    target = "Each quarter service fees minus credits must average at least $75."
    assert _bind(stop, target=target).operator == "<"
    with pytest.raises(ValueError):
        _bind("I sell if the net average is at least $75 each quarter.",
              target="Quarterly service fees must average less than $75.", operator="<")


@pytest.mark.parametrize("stop,count", [
    ("I exit if the two-quarter average of service fees is below $75.", 2),
    ("I sell if service fees total less than $75 over two quarters.", 1),
    ("I sell if quarterly service fees from accounts active after twelve months fall below $75.", 1),
])
def test_a_single_aggregate_or_maturity_is_not_a_run_of_misses(stop, count):
    assert _bind(stop, count=count).count == 1


@pytest.mark.parametrize("stop", [
    "I revisit my position if quarterly service fees are below $75.",
    "I review if quarterly service fees are below $75.",
    "Quarterly service fees below $75 are a warning.",
    "I'd consider selling if quarterly service fees were below $75.",
    "I don't sell if quarterly service fees are below $75.",
    "I refuse to sell if quarterly service fees are below $75.",
    "I have no reason to sell if quarterly service fees are below $75.",
    "I rule out an exit if quarterly service fees are below $75.",
    "I only sell if quarterly service fees are below $75 and costs rise.",
    "I sell if quarterly service fees are below $75 unless taxes fall.",
    "I sell only if quarterly service fees are below $75.",
    "I sell if quarterly service fees are below $75 or costs exceed $55.",
    "I sell if quarterly service fees are below $75 or higher.",
    "I sell if quarterly service fees are below $75 in 2026.",
    "I sell if service fees are below $75 in the second quarter.",
    "I sell if service fees are below $75 for two quarters.",
    "I sell if service fees are below $75 in consecutive quarters.",
    "I sell if service fees are below $75 twice.",
    "I sell if service fees are below $75 in each of the last two quarters.",
    "I sell if quarterly service fees are below $75 in two reports.",
    "I sell if quarterly service fees are below $75 for three weeks.",
    "I sell if service fees are below $75 for two fiscal quarters.",
    "I sell if service fees are below $75 in both quarters.",
    "I sell if quarterly service fees are below $75 and I see support costs rising.",
    "I sell if quarterly service fees are below $75 while sales are growing.",
    "I sell if quarterly service fees are below $75 if sales decline.",
])
def test_nondecisive_qualified_or_repeated_exits_are_not_single_comparisons(stop):
    with pytest.raises(ValueError):
        _bind(stop)


@pytest.mark.parametrize("changes", [
    {"threshold": "75"}, {"threshold": "$70"}, {"metric": "licence fees"},
    {"operator": "<="}, {"kind": "decrease"}, {"count": 2}, {"cadence": "year"},
    {"extra": {"break2": "I also sell if taxes rise above $90."}},
    {"extra": {"break2": "But only if usage also falls."}},
    {"extra": {"break2": "This has to happen twice."}},
    {"extra": {"break2": "This must happen in two quarters."}},
    {"extra": {"break2": "A single result is not enough."}},
    {"extra": {"break2": "No action on a single miss."}, "cited": ["break1"]},
    {"extra": {"break2": "This must also coincide with shrinking backlog."}, "cited": ["break1"]},
    {"extra": {"break2": "I also require customer churn to rise."}, "cited": ["break1"]},
])
def test_rejects_inconsistent_or_incomplete_measurements(changes):
    with pytest.raises(ValueError):
        _bind(_EXIT, **changes)


@pytest.mark.parametrize("stop, changes", [
    ("I expect growth.", {}),
    ("I sell below that amount.", {"cited": ["must1"]}),
    ("I sell below that amount.", {"cited": ["break1"]}),
    ("I sell below that amount.", {"extra": {"must2": "Tax must stay below $50."}}),
    ("I sell above that amount.", {}),
    ("I sell below that ceiling.", {}),
    ("I sell if annual service fees are below that amount.", {}),
    ("I sell if international service fees are below that amount.", {}),
    ("I sell if maintenance costs fall below that amount.", {}),
    ("I sell if margin falls below that amount.", {}),
    ("I sell if service fees are below $70.", {}),
    ("I sell if service fees are below £75.", {}),
    ("I sell if service fees are below $75 per transaction.", {}),
    ("I sell if service fees are at most $75.", {}),
    ("I sell if service fees are below $75 per account.", {"operator": ">"}),
    ("I sell below that amount.", {"extra": {"must2": "I also track refunds."}, "metric": "refunds"}),
    ("I sell below that $55 floor.", {"condition_id": "break1", "threshold": "$55", "operator": "<"}),
])
def test_unproven_target_links_are_rejected(stop, changes):
    with pytest.raises(ValueError):
        _bind(stop, target=_TARGET, **changes)

from decimal import Decimal

import pytest

from app.services.alert_measurements import Measurement
from app.services.plan_predicate import bind_predicate


def _bind(target, stop, *, extra=None, **fields):
    data = dict(condition_id="must1", metric="default losses", threshold="250 basis points",
                operator="<=", kind="level", cadence="quarter", count=1, calculation="ratio", readings=[])
    return bind_predicate(Measurement(**(data | fields)), {"must1": target, "break1": stop, **(extra or {})})


def test_proportional_limit_and_named_reference_are_grounded_in_the_rule():
    target = "Quarterly default losses must stay at or below 250 basis points of principal."
    stop = "I leave if a quarter ends above that ceiling."
    rule = _bind(target, stop)
    assert (rule.operator, rule.limit, rule.unit, rule.kind) == (">", Decimal("2.5"), "%", "level")
    assert rule.threshold == "250 basis points" and rule.condition == stop
    assert target in rule.text


def test_less_than_is_a_comparison_not_a_deduction():
    with pytest.raises(ValueError):
        _bind("Annual revenue must be less than $100.",
              "I exit if annual net revenue is at least $100.", metric="revenue",
              threshold="$100", operator="<", cadence="year")


@pytest.mark.parametrize("kwargs", [
    {"kind": "increase"}, {"operator": "<"}, {"threshold": "250"},
    {"metric": "interest costs"}, {"cadence": "month"}, {"count": 2},
    {"extra": {"must2": "Fees must stay below 8% of principal."}},
    {"extra": {"break2": "I sell if losses exceed 4%."}},
])
def test_rejects_tampered_predicate_and_ambiguous_limits(kwargs):
    with pytest.raises(ValueError):
        _bind("Quarterly default losses must stay at most 250 basis points of principal.",
              "I leave if a quarter ends above that ceiling.", **kwargs)


@pytest.mark.parametrize("stop", [
    "Any quarter below that ceiling.", "I leave if losses reach that level.",
    "I sell if costs exceed 250 basis points.", "I sell if default losses exceed 250%.",
    "I exit if annual default losses exceed 250 basis points.",
    "I exit if default losses are above 250 basis points and returns below 4%.",
    "I exit if default losses are not above 250 basis points.",
    "I sell if default losses exceed 250 basis points in 2025.",
    "I leave if a quarter ends above that floor.",
    "I leave if the annual figure is above that ceiling.",
    "I leave if a monthly reading comes in above that ceiling.",
    "I leave if shipping charges are above that ceiling.",
    "I leave if default losses exceed 250 percentage points.",
    "I leave if consolidated default losses are above 250 basis points.",
    "I sell if default losses exceed 250 basis points and demand falls.",
    "I leave if defaults fall below that ceiling or rise above that ceiling.",
])
def test_requires_a_unique_applicable_exit(stop):
    with pytest.raises(ValueError):
        _bind("Quarterly default losses must stay at most 250 basis points of principal.", stop)


def test_word_numbers_and_explicit_linked_exit_keep_comparison_and_units():
    rule = _bind("The line must deliver at least eight boxes per shift each month.",
                 "Below 8 boxes per shift in a month and I sell.", metric="boxes per shift",
                 threshold="eight boxes", operator=">=", cadence="month")
    assert (rule.operator, rule.limit, rule.unit) == ("<", 8, "number")


def test_growth_gap_is_not_a_percent_of_a_base():
    rule = _bind("Unit prices and costs should move together.",
                 "An annual gap of more than five percentage points ends the case.",
                 condition_id="break1", metric="annual gap", threshold="five percentage points",
                 operator=">", calculation="change", cadence="year")
    assert (rule.operator, rule.limit, rule.unit) == (">", 5, "points")


def test_referenced_stop_cannot_change_the_comparison_window():
    with pytest.raises(ValueError):
        _bind("Annual default losses must be at most 250 basis points of principal.",
              "A quarter above that ceiling ends it.", cadence="year")


def test_count_and_direction_come_from_the_exit_not_the_model():
    target = "Use net shipments, excluding returned orders."
    stop = "I sell if net shipments fall by more than 12% for two consecutive quarters."
    fields = dict(condition_id="break1", metric="net shipments", threshold="12%", kind="decrease",
                  operator=">", calculation="change", count=2)
    assert _bind(target, stop, **fields).count == 2
    with pytest.raises(ValueError):
        _bind(target, stop, **(fields | {"count": 1}))


@pytest.mark.parametrize("stop, valid", [
    ("Below 8 boxes per shift in a month and I sell.", True),
    ("Below 7 boxes per shift in a month and I sell.", False),
    ("Below 8 boxes per hour in a month and I sell.", False),
    ("Above 8 boxes per shift in a month and I sell.", False),
])
def test_exit_quote_can_supply_the_limit_for_the_same_target(stop, valid):
    def bind():
        return _bind("Output must be at least eight boxes per shift each month.",
                     stop, metric="boxes per shift", threshold="8 boxes per shift",
                     operator="<", cadence="month")
    if valid:
        assert bind().operator == "<"
    else:
        with pytest.raises(ValueError):
            bind()

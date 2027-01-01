from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.figure_catalog import figures
from app.services.quantity_math import Quantity, evaluate
from app.services.quantity_units import source_quantities


def units(*sentences):
    sources = {str(i): text for i, text in enumerate(sentences)}
    return [q.unit for q in source_quantities(sources, figures(sources, "f")).values()]


def test_local_units_and_exact_values_survive_shared_sentences():
    facts = {"a": "34 MMBtu of gas per ton of ammonia at an actual delivered cost of $4.80 per MMBtu."}
    assert source_quantities(facts, figures(facts, "f")) == {
        "f1": Quantity(34, "mmbtu/ton"), "f2": Quantity(Fraction(24, 5), "$/mmbtu"),
    }
    assert units("£315 per ton, €40 per hour for three months.") == ["£/ton", "€/hour", "month"]


def test_inheritance_is_confined_to_a_direct_cost_comparison():
    assert units("$1,040 per ton versus $990 in Q3 last year.", "$908 per ton, up from $802.") == [
        "$/ton", "$/ton", "$/ton", "$/ton",
    ]
    assert units("$1 per day and $2. Up from $3.", "$4 per unit, down from £5.",
                 "€7 per tray versus €8 per crate.") == ["$/day", "$", "$", "$/unit", "£", "€/tray", "€/crate"]


def test_generic_counts_are_not_assigned_arbitrary_nouns():
    assert units("Sales of 1 million, 80% retention, 150 bps and 3x leverage.") == [
        "number", "%", "points", "number",
    ]
    assert units("120 pods delivered.", "£3 per pod.") == ["pod", "£/pod"]
    assert units("480,000 rooms, 20,000 additions and 9,200 closures.") == ["number"] * 3
    assert units("1,600 million available seat miles at 83% load; launches flew 600 million at 61%.") == [
        "number", "%", "number", "%",
    ]


def test_units_are_attached_only_to_exact_source_spans():
    with pytest.raises(ValueError):
        source_quantities({"a": "£5 per day."}, figures({"a": "£4 per day."}, "f"))


def test_hyphens_do_not_discard_duration_units_or_create_an_implicit_basis():
    assert units("The 45-day period followed a six-week shutdown.", "A 12-month lease cost £50.") == [
        "day", "week", "month", "£",
    ]
    assert units("A 20-point change and a 3-fold split.") == ["number", "number"]


def test_declared_conversion_requires_the_correct_units_and_orientation():
    facts = {"a": "Intake was 8 US short tons of raw material. Shipped 12,000 pounds of product.",
             "b": "The report uses 2,000 pounds per short ton."}
    readings = list(source_quantities(facts, figures(facts, "f")).values())
    assert readings == [Quantity(8, "short ton"), Quantity(12000, "pound"), Quantity(2000, "pound/short ton")]
    plan = Plan(steps=[Step(operation="multiply", inputs=["r1", "r3"]),
                       Step(operation="percentage", inputs=["r2", "s1"])], outputs=["s2"])
    assert evaluate(plan, readings) == Quantity(75, "%")
    for other in ("8 long tons", "8 tons", "8 short kilograms"):
        changed = {**facts, "a": facts["a"].replace("8 US short tons", other)}
        with pytest.raises(ValueError):
            evaluate(plan, list(source_quantities(changed, figures(changed, "f")).values()))


def test_conversion_rates_are_generic_and_never_assumed():
    assert units("20 large crates of goods and 300 small boxes of units.",
                 "Each shipment used 15 small boxes per large crate.") == [
        "large crate", "small box", "small box/large crate",
    ]
    assert units("7 tons of ore, 8 kg of metal, 2 GW of capacity and 7 MW of demand.") == [
        "ton", "kg", "GW", "MW",
    ]
    assert units("£8 per metric ton shipped versus £4 per metric ton sold.") == [
        "£/metric ton", "£/metric ton",
    ]
    with pytest.raises(ValueError):
        units("€11 per piece per month.")

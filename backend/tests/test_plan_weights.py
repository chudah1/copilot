from decimal import Decimal

import pytest

from app.services.alert_measurements import Measurement
from app.services.calculation_engine import Amount, Plan, Step, execute, validate_shape
from app.services.plan_operands import bind_operands
from app.services.plan_predicate import Predicate
from app.services.plan_weights import weighted_periods


def _check(definition, unit, facts, rows, steps):
    test = Measurement(
        condition_id="must1", metric=definition, threshold="3", operator=">=", kind="level",
        cadence="quarter", count=1, calculation="ratio",
        readings=[dict(fact_id=k, quantity=q, metric=m, status="actual", period="Q3 2026") for k, q, m in rows],
    )
    rule = Predicate("Below 3 and I exit.", "<", Decimal(3), unit, "3", "level", "quarter", 1, definition)
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=[f"s{len(steps)}"])
    validate_shape(plan, len(rows), allow_shared=True)
    operands = bind_operands(test, facts)
    periods = weighted_periods(test, rule, plan, operands, facts)
    assert periods == [8107] * len(rows)
    amounts = [Amount(o.value, o.unit, p) for o, p in zip(operands, periods, strict=True)]
    return execute(plan, amounts, allow_shared=True)[plan.outputs[0]].decimal()


def _price(*, swap=False, owner="agency", extra="", noun="packages", scope="net", date="Q3 2026",
           deduction="fees collected", basis="package", heading="fees", rate="20%", definition=""):
    facts = {"f1": f"The final statement covers {date}.",
             "f2": f"It charged £2 each on 100 small packages and £4 each on 300 large {noun}.",
             "f3": f"The {owner} withheld {rate} of the {deduction}."}
    if extra:
        facts["f4"] = extra
    rows = [("f2", "£2", "charged"), ("f2", "£4", "charged"),
            ("f2", "100", "small packages"), ("f2", "300", f"large {noun}"),
            ("f3", rate, f"{owner} withheld")]
    steps = [("multiply", "r1 r4" if swap else "r1 r3"), ("multiply", "r2 r3" if swap else "r2 r4"),
             ("add", "s2 s1"), ("multiply", "r5 s3"), ("subtract", "s3 s4"), ("add", "r4 r3"),
             ("divide", "s5 s6")]
    return _check(f"Quarterly {scope} {heading} per {basis} after the agency's cut. {definition}", "£",
                  facts, rows, steps)


def test_weighted_rate_deducts_only_named_share_and_matches_count_to_price():
    assert _price() == Decimal("2.8")


@pytest.mark.parametrize("changes", [
    {"swap": True}, {"owner": "seller"}, {"noun": "bags"}, {"scope": "gross"}, {"date": "Q3 2025"},
    {"extra": "It charged £8 each on 200 bulky packages."},
    {"extra": "An earlier statement relates to Q1 2025."},
    {"deduction": "inventory"}, {"basis": "customer"}, {"heading": "losses"}, {"rate": "110%"},
    {"basis": "unique package"}, {"basis": "distinct package"},
    {"extra": "A Q1 adjustment affected the price."},
])
def test_wrong_volume_counterparty_or_period_is_not_a_net_price(changes):
    with pytest.raises(ValueError):
        _price(**changes)


@pytest.mark.parametrize("basis", ["paying subscriber", "paid advertisement", "paid small package"])
def test_an_excluded_population_does_not_prove_the_paying_unit(basis):
    with pytest.raises(ValueError):
        _price(basis=basis, definition="Free shipments do not count.", extra="One shipment was free. Free shipments rose.")


def _yield(*, swap=False, missing=False, gross="wet", fraction="moisture", unit="grams", size="kg",
           product="resin", heading="Total grams of resin recovered per dry kg across the combined process.",
           location=""):
    facts = {"h": f"Q3 2026 report covering the combined process at {location}.",
             "a": "A: 500 wet kg, 20% moisture, 400 grams of resin recovered.",
             "b": f"B: 200 {gross} {size}, 50% {fraction}, 600 {unit} of {product} recovered."}
    rows = [("a", "500", "wet kg"), ("a", "20%", "moisture"), ("a", "400", "resin recovered"),
            ("b", "200", f"{gross} {size}"), ("b", "50%", fraction), ("b", "600", f"{product} recovered")]
    if missing:
        facts["c"] = "C: 200 wet kg, 10% moisture, 50 grams of resin recovered."
    steps = [("multiply", "r1 r5" if swap else "r1 r2"), ("subtract", "r1 s1"),
             ("multiply", "r4 r2" if swap else "r4 r5"), ("subtract", "r4 s3"),
             ("add", "r6 r3"), ("add", "s2 s4"), ("divide", "s5 s6")]
    return _check(heading, "number", facts, rows, steps)


def test_each_reported_quantity_has_its_own_adjustment():
    assert _yield() == 2


@pytest.mark.parametrize("location", ["East Ridge", "Ridgeline"])
def test_a_named_facility_needs_a_matching_source_heading(location):
    heading = f"Total grams of resin recovered per dry kg of {location} output across the combined process."
    assert _yield(heading=heading, location=location) == 2
    with pytest.raises(ValueError):
        _yield(heading=heading, location="West Ridge")


@pytest.mark.parametrize("changes", [
    {"swap": True}, {"missing": True}, {"gross": "dry"}, {"fraction": "purity"},
    {"unit": "ounces"}, {"size": "tons"}, {"product": "charcoal"},
    {"heading": "Total ounces of resin recovered per dry kg across the combined process."},
    {"heading": "Total grams of resin recovered per dry 12."},
])
def test_dry_quantity_cannot_use_another_adjustment_or_mixed_units(changes):
    with pytest.raises(ValueError):
        _yield(**changes)

from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.figure_catalog import figures
from app.services.quantity_math import Quantity, equivalent, evaluate
from app.services.semantic_units import check_units


def checked(limit, report, *declared, definition=""):
    rules, facts = {"break": limit, "must": definition}, {"fact": report}
    catalog = figures(rules, "c") | figures(facts, "f")
    assert len(catalog) == len(declared)
    return check_units(catalog, rules | facts, dict(zip(catalog, declared, strict=True)), "c1")


def plan(*instructions):
    return Plan(steps=[Step(operation=op, inputs=args) for op, *args in
                       (instruction.split() for instruction in instructions)],
                outputs=[f"s{len(instructions)}"])


def test_reader_never_supplies_the_amount_or_the_scale():
    values = checked("Below one third", "We returned 12,030 units of 36,090 shipped.", "%", "number", "number")
    assert values["c1"] == Quantity(Fraction(100, 3), "%")
    assert evaluate(plan("percentage r1 r2"), [values["f1"], values["f2"]]) == values["c1"]
    assert checked("Above 50 bps", "Returns were 1.5%.", "points", "%") == {
        "c1": Quantity(Fraction(1, 2), "points"), "f1": Quantity(Fraction(3, 2), "%")}


def test_explicit_conversion_binds_both_sides_and_uses_only_reported_factor():
    values = checked("More than $3 per payable pound.", "We used 2 dry metric tonnes at a cost of $9,000.",
                     "$/pound", "pound/tonne", "tonne", "$", definition="Use 2,204.62 pounds to the metric tonne.")
    operands = [values["c2"], values["f1"], values["f2"]]
    a = plan("multiply r1 r2", "divide r3 s1")
    b = plan("divide r3 r2", "divide s1 r1")
    assert equivalent(a, b, operands)
    assert evaluate(a, operands) == Quantity(Fraction(900000, 440924), "$/pound")
    assert checked("Over 50%", "Reported 6 small boxes per large crate.", "%", "small box/large crate")


def test_stock_divided_by_annual_flows_preserves_years():
    values = checked("More than four years", "Builds cost £450. In the first twelve months "
                     "we received £110 before £10 of fees.", "year", "£", "month", "£/year", "£/year")
    assert evaluate(plan("subtract r2 r3", "divide r1 s1"),
                    [values[r] for r in ("f1", "f3", "f4")]) == Quantity(Fraction(9, 2), "year")
    assert checked("Less than 10%", "Our €12 a year compares with €14 in final annual fees.", "%", "€/year", "€/year")


def test_capacity_counts_and_elapsed_durations_are_different():
    values = checked("Below 80%", "In a 30-day period we staffed 12 rooms for 20 days, "
                     "logging 180 occupied room days, including 12 of those days at weekends.",
                     "%", "day", "number", "day", "day", "day")
    assert [q.unit for q in values.values()] == ["%", "day", "number", "day", "day", "day"]
    assert checked("Below 80%", "Used 40 bed-days.", "%", "bed day")


def test_a_parallel_price_and_volume_pair_requires_an_explicit_matching_basis():
    rules = {"break": "Below 85%."}
    facts = {"a": "We earned $3 per crate on 100 crates a day.",
             "b": "We signed for 40 at $2 and 25 at $4, both on the same daily basis."}
    units = {"c1": "%", "f1": "$/crate", "f2": "crate/day", "f3": "crate/day",
             "f4": "$/crate", "f5": "crate/day", "f6": "$/crate"}
    for phrase in ("same daily basis", "same monthly basis", "new daily basis", "new basis. Others used the same daily basis"):
        report = {**facts, "b": facts["b"].replace("same daily basis", phrase)}
        catalog = figures(rules, "c") | figures(report, "f")
        if phrase == "same daily basis":
            assert check_units(catalog, rules | report, units, "c1")["f6"] == Quantity(4, "$/crate")
        else:
            with pytest.raises(ValueError):
                check_units(catalog, rules | report, units, "c1")


@pytest.mark.parametrize("sentence,unit", [
    ("Fees were £10.", "$"), ("Fees were £10.", "number"), ("Fees were 10.", "£"),
    ("Spent £10 per month.", "£"), ("Spent £10 per month.", "£/year"),
    ("We paid £10 in the quarter.", "£/year"), ("Annual report: cash on hand was £10.", "£/year"),
    ("Volume was 4 tonnes.", "ton"), ("Volume was 4 short tons.", "tonne"),
    ("We produced 2 MW.", "mW"), ("We produced 2 MW.", "number"),
    ("Use 5 pounds to the metric tonne.", "tonne/pound"),
    ("Use 0 kg per tonne.", "kg/tonne"), ("Use 15 kg per tonne.", "kg"),
    ("Use 15 kg per tonne.", "kg/lb"), ("Use 15 kg per tonne.", "kg/tonne/hour"),
    ("Paid £10 per unit per month.", "£/unit"), ("Ran for 3 months.", "year"),
    ("Logged 12 occupied room days.", "number"), ("Logged 12 of those days.", "number"),
    ("Could use 2 kg per number.", "kg/number"), ("Our fee was 2% a month.", "%"),
    ("We raised 2% per month.", "%"), ("We raised 2%.", "points"), ("We raised 2%.", "number"),
    ("Sales totaled 12 items.", "item/hour"), ("Sales totaled 12 items.", "sales"),
    ("We had 12 items.", "items + 2"), ("Used 12 kg.", "kɡ"),
    ("As of June 30, balances were flat.", "number"), ("At 31 March, sales fell.", "number"),
    ("Quarter 3 showed improvement.", "number"), ("In 2025, sales rose.", "number"),
    ("As of 06/30, sales rose.", "number"),
])
def test_invented_units_dates_and_unproven_conversions_are_not_operands(sentence, unit):
    with pytest.raises(ValueError):
        checked("Over 5%", sentence, "%", unit)


def test_unselected_metadata_does_not_enter_a_calculation():
    facts = {"fact": "As of June 30, assets were £50."}
    rules = {"break": "Below £60."}
    catalog = figures(rules, "c") | figures(facts, "f")
    declared = {"f2": "£", "c1": "£"}
    assert check_units(catalog, facts | rules, declared, "c1") == {
        "c1": Quantity(60, "£"), "f2": Quantity(50, "£")}
    for invalid in ({"f2": "£"}, {**declared, "f99": "number"}):
        with pytest.raises(ValueError):
            check_units(catalog, facts | rules, invalid, "c1")
    with pytest.raises(ValueError):
        check_units(catalog, rules | {"fact": facts["fact"].replace("£50", "£10")}, declared, "c1")
    with pytest.raises(ValueError):
        checked("Below £40", "Costs were $30.", "£", "$")

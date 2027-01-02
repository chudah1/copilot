from fractions import Fraction

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.figure_catalog import figures
from app.services.quantity_math import Quantity, equivalent, evaluate
from app.services.semantic_units import inferred_quantities


def inferred(limit, *reports, definition=""):
    rules = {"break": limit, "must": definition}
    facts = {f"fact{i}": report for i, report in enumerate(reports)}
    catalog = figures(rules, "c") | figures(facts, "f")
    return inferred_quantities(catalog, rules | facts, set(catalog) - {"c1"}, "c1")


def plan(*instructions):
    return Plan(steps=[Step(operation=op, inputs=args) for op, *args in
                       (instruction.split() for instruction in instructions)],
                outputs=[f"s{len(instructions)}"])


def test_reader_never_supplies_the_amount_or_the_scale():
    values = inferred("Below one third", "We returned 12,030 units of 36,090 shipped.")
    assert values["c1"] == Quantity(Fraction(100, 3), "%")
    assert values["f1"] == Quantity(12030, "number") and values["f2"] == Quantity(36090, "number")
    assert evaluate(plan("percentage r1 r2"), [values["f1"], values["f2"]]) == values["c1"]
    assert inferred("Above 50 bps", "Returns were 1.5%.") == {
        "c1": Quantity(Fraction(1, 2), "points"), "f1": Quantity(Fraction(3, 2), "%")}


def test_explicit_conversion_binds_both_sides_and_uses_only_reported_factor():
    values = inferred("More than $3 per payable pound.", "We used 2 dry metric tonnes at a cost of $9,000.",
                      definition="Use 2,204.62 pounds to the metric tonne.")
    assert [q.unit for q in values.values()] == ["$/pound", "pound/tonne", "tonne", "$"]
    operands = [values["c2"], values["f1"], values["f2"]]
    a = plan("multiply r1 r2", "divide r3 s1")
    b = plan("divide r3 r2", "divide s1 r1")
    assert equivalent(a, b, operands)
    assert evaluate(a, operands) == Quantity(Fraction(900000, 440924), "$/pound")
    assert inferred("Over 50%", "Reported 6 small boxes per large crate.")["f1"] == Quantity(6, "small box/large crate")


def test_stock_divided_by_annual_flows_preserves_years():
    values = inferred("More than four years", "Builds cost £450. In the first twelve months "
                      "we received £110 before £10 of fees.")
    assert [q.unit for q in values.values()] == ["year", "£", "month", "£/year", "£/year"]
    assert evaluate(plan("subtract r2 r3", "divide r1 s1"),
                    [values[r] for r in ("f1", "f3", "f4")]) == Quantity(Fraction(9, 2), "year")
    fees = inferred("Less than 10%", "Our €12 a year compares with €14 in final annual fees.")
    assert [q.unit for q in fees.values()] == ["%", "€/year", "€/year"]


def test_capacity_counts_and_elapsed_durations_are_different():
    values = inferred("Below 80%", "In a 30-day period we staffed 12 rooms for 20 days, "
                      "logging 180 occupied room days, including 12 of those days at weekends.")
    assert [q.unit for q in values.values()] == ["%", "day", "number", "day", "day", "day"]
    assert inferred("Below 80%", "Used 40 bed-days.")["f1"] == Quantity(40, "day")


def test_parallel_duration_by_group_needs_matching_prepositions_and_no_competing_unit():
    values = inferred("Above 20%", "We recorded 60 hours worked by employees and 40 by contractors.",
                      "We recorded 60 hours worked by employees and 40 jobs by contractors.",
                      "We recorded 60 hours worked by employees and 40 in storage.")
    assert [q.unit for q in values.values()] == ["%", "hour", "hour", "hour", "number", "hour", "number"]


def test_a_parallel_price_and_volume_pair_requires_an_explicit_matching_basis():
    revenue = "We earned $3 per crate on 100 crates a day."
    comparison = plan("multiply r1 r2", "multiply r3 r4", "multiply r5 r6", "add s2 s3", "percentage s4 s1")
    for phrase in ("same daily basis", "same monthly basis", "new daily basis", "new basis. Others used the same daily basis"):
        values = inferred("Below 85%.", revenue, f"We signed for 40 at $2 and 25 at $4, both on the {phrase}.")
        inputs = [values[f"f{i}"] for i in range(1, 7)]
        if phrase == "same daily basis":
            assert [q.unit for q in inputs] == ["$/crate", "crate/day", "crate/day", "$/crate", "crate/day", "$/crate"]
            assert evaluate(comparison, inputs) == Quantity(60, "%")
        else:
            assert [q.unit for q in inputs[2:]] == ["number", "$", "number", "$"]
            with pytest.raises(ValueError, match="Incompatible"):
                evaluate(comparison, inputs)


@pytest.mark.parametrize("sentence,expected", [
    ("Fees were £10.", Quantity(10, "£")), ("Fees were 10.", Quantity(10, "number")),
    ("Spent £10 per month.", Quantity(10, "£/month")),
    ("We paid £10 in the quarter.", Quantity(10, "£")),
    ("Annual report: cash on hand was £10.", Quantity(10, "£")),
    ("Volume was 4 tonnes.", Quantity(4, "tonne")), ("Volume was 4 short tons.", Quantity(4, "short ton")),
    ("We produced 2 MW.", Quantity(2, "MW")), ("We produced 2 mW.", Quantity(2, "mW")),
    ("Use 5 pounds to the metric tonne.", Quantity(5, "pound/tonne")),
    ("Use 15 kg per tonne.", Quantity(15, "kg/tonne")), ("Ran for 3 months.", Quantity(3, "month")),
    ("Logged 12 occupied room days.", Quantity(12, "day")), ("Logged 12 of those days.", Quantity(12, "day")),
    ("We raised 2%.", Quantity(2, "%")), ("Sales totaled 12 items.", Quantity(12, "number")),
    ("Used 12 kg.", Quantity(12, "kg")),
])
def test_inference_preserves_explicit_units_and_never_invents_rates(sentence, expected):
    assert inferred("Over 5%", sentence)["f1"] == expected


def test_unselected_metadata_does_not_enter_a_calculation():
    facts = {"fact": "As of June 30, assets were £50."}
    rules = {"break": "Below £60."}
    catalog = figures(rules, "c") | figures(facts, "f")
    assert inferred_quantities(catalog, facts | rules, {"f2"}, "c1") == {
        "c1": Quantity(60, "£"), "f2": Quantity(50, "£")}
    with pytest.raises(ValueError):
        inferred_quantities(catalog, facts | rules, {"f2"}, "c99")
    with pytest.raises(ValueError):
        inferred("Below £40", "Costs were $30.")


def test_only_the_selected_occurrences_and_limit_supply_measurements():
    rules = {"break": "Below one third"}
    facts = {"fact": "On 30 June, 12 of 36 tickets were unused. Revenue was £40."}
    catalog = figures(rules, "c") | figures(facts, "f")
    selected = {"f2", "f3"}
    assert inferred_quantities(catalog, rules | facts, selected, "c1") == {
        "c1": Quantity(Fraction(100, 3), "%"), "f2": Quantity(12, "number"), "f3": Quantity(36, "number")}
    for invalid in ({"f1"}, {"f99"}, {"c1", "f2"}):
        with pytest.raises(ValueError):
            inferred_quantities(catalog, rules | facts, invalid, "c1")
    with pytest.raises(ValueError):
        inferred_quantities(catalog, rules | {"fact": facts["fact"].replace("12", "99")}, selected, "c1")


def test_recurring_prices_share_only_the_same_count_basis():
    q = inferred("Below 90%", "We had 800 basic seats at $9 per month and 500 premium seats at $15.",
                 "Now we have 400 basic seats at $12, plus $400 per month. We bought 3 desks at $25.")
    assert [v.unit for v in q.values()] == [
        "%", "number", "$/month", "number", "$/month", "number", "$/month", "$/month", "number", "$"]
    with pytest.raises(ValueError, match="Ambiguous"):
        inferred("Below 90%", "We had 10 seats at $9 per month, 3 seats at $80 per year and 5 seats at $12.")
    assert inferred("Below 90%", "We had 3 seats at $4 per day and 2 seats at $5 upfront.")["f4"].unit == "$"


def test_coordinated_charges_share_a_trailing_mass_basis_but_standalone_amounts_do_not():
    q = inferred("Above €100", "Sold 5 dry tonnes at €20 per tonne, with a €4 regional premium "
                 "and €2 shipping fee per tonne sold. Fees totalled €10.")
    assert [v.unit for v in q.values()] == ["€", "tonne", "€/tonne", "€/tonne", "€/tonne", "€"]
    assert evaluate(plan("add r2 r3", "subtract s1 r4", "multiply r1 s2"),
                    [q[f"f{i}"] for i in range(1, 5)]) == Quantity(110, "€")


def test_capacity_durations_follow_parallel_clauses_without_retyping_counts():
    q = inferred("Over 15%", "Two locations each recorded 400 chamber hours and three sites each recorded 200.",
                 "We lost 95 booked hours in the east and 45 in the west.",
                 "Of those hours, other sites completed 10 by Friday. We also hired 4 operators.")
    assert [v.unit for v in q.values()] == [
        "%", "number", "hour", "number", "hour", "hour", "hour", "hour", "number"]
    assert inferred("Less than £9 per additional trading hour.", "Takings were £60 for 6 extra hours.") == {
        "c1": Quantity(9, "£/hour"), "f1": Quantity(60, "£"), "f2": Quantity(6, "hour")}


def test_si_energy_rescaling_is_exact_and_uses_the_selected_price_denominator():
    q = inferred("Under £1m", "Generated 0.25 TWh at £68/MWh against a quote of £54 per gross MWh.")
    assert q == {"c1": Quantity(1000000, "£"), "f1": Quantity(250000, "MWh"),
                 "f2": Quantity(68, "£/MWh"), "f3": Quantity(54, "£/MWh")}
    assert evaluate(plan("subtract r2 r3", "multiply r1 s1"),
                    [q["f1"], q["f2"], q["f3"]]) == Quantity(3500000, "£")
    assert inferred("Under £60 per MWh", "The price is £1 per GWh.")["f1"] == Quantity(Fraction(1, 1000), "£/MWh")
    assert inferred("Under £3", "Capacity is 1 MW at £40/MWh.")["f1"].unit == "MW"


def test_per_unit_prices_include_shipped_counts_and_a_linked_limit_but_not_cash_credits():
    facts = {"fact1": "We delivered 920 boxes at $8 a box before $180 of customer credits.",
             "fact2": "Haulage cost $1.95 per delivered box and storage was $70."}
    rules = {"must1": "Retain at least $2 per delivered box left after expenses.",
             "break1": "I sell if that spread falls below $2."}
    catalog = figures(rules, "c") | figures(facts, "f")
    q = inferred_quantities(catalog, rules | facts, set(figures(facts, "f")), "c2")
    assert [v.unit for v in q.values()] == ["$/box", "box", "$/box", "$", "$/box", "$"]
    unrelated = dict(rules, break1="I sell if cash falls below $2.")
    q = inferred_quantities(figures(unrelated, "c") | figures(facts, "f"), unrelated | facts,
                            set(figures(facts, "f")), "c2")
    assert q["c2"].unit == "$"


def test_duration_rates_and_overlapping_time_are_on_the_same_basis():
    q = inferred("Below 80%", "Four presses worked October 1–6 inclusive, each scheduled 10 hours per day.",
                 "Service stopped for 23 booked press-hours and repairs for 12, including 3 press-hours when both applied.")
    assert [v.unit for v in q.values()] == ["%", "number", "day", "hour/day", "hour", "hour", "hour"]


def test_clock_basis_preserves_a_half_unit_quote_when_mixing_seconds_and_minutes():
    q = inferred("Below 12%", "We sold 780 twenty-second slots and 600 one-minute slots.",
                 "Last year's rate was £17 per paid half-minute.")
    assert [v.unit for v in q.values()] == ["%", "number", "second", "number", "second", "£/second"]
    assert q["f4"].value == 60 and q["f5"].value == Fraction(17, 30)


@pytest.mark.parametrize("denominator", ["quarter-minute", "fifteen-minute", "two hours", "half-minute or hour"])
def test_cannot_treat_an_unknown_or_ambiguous_duration_as_one_whole_unit(denominator):
    with pytest.raises(ValueError):
        inferred("Below 12%", f"We paid £33 per {denominator}.")


def test_period_column_slash_is_not_a_price_denominator():
    q = inferred("Under 3", "May / June respectively: 250 / 290 jobs on 35 / 38 machines.")
    assert [v.unit for v in q.values()] == ["number"] * 5


def test_calendar_comparisons_and_ordinary_transfers_are_not_rates():
    q = inferred("Over 5%", "Cash was £20 a year ago and £30 today.",
                 "We had 12 shares outstanding and 3 new shares issued to the sellers.")
    assert [v.unit for v in q.values()] == ["%", "£", "£", "number", "number"]
    assert inferred("Above four years", "Cost was £80. In the first 12 months we received £20.")["f3"].unit == "£/year"


@pytest.mark.parametrize("report", [
    "As of June 30, balances were flat.", "At 31 March, sales fell.", "Quarter 3 showed improvement.",
    "Fees were £30 and $50.", "We paid 3% per month.", "Our fee was 2% a month.", "As of 06/30, revenue was flat.",
    "We paid £10 per parcel per month.", "The cost was £5 shipping per tonne per week.",
    "We paid £10 per parcel a month.", "The rate was £6 per day or week.", "On 3/15, sales grew.",
    "The period ended in 2026.", "Reported 1 kg per number.", "Used 0 kg per tonne.",
])
def test_inference_fails_closed_on_ambiguous_or_unsupported_sources(report):
    with pytest.raises(ValueError):
        inferred("Over 5%", report)

from fractions import Fraction

import pytest

from app.services.alert_measurements import Measurement, Reading
from app.services.plan_operands import bind_operands, normalize_numbers, period_key


def _bind(source, *pairs, independent=False):
    readings = [Reading(fact_id="fact1", metric=metric, quantity=quote, period="", status="actual")
                for metric, quote in pairs]
    test = Measurement(condition_id="break1", metric="cost", threshold="$1", operator=">",
                       kind="level", cadence="year", count=1, calculation="ratio", readings=readings)
    return bind_operands(test, {"fact1": source}, independent=independent)


def test_shared_series_is_bound_in_source_order_not_model_order():
    source = "Paid invoices totalled €6.4 million in January and €5.8 million in February."
    second, first = _bind(source, ("paid invoices", "€5.8 million"), ("paid invoices", "€6.4 million"))
    assert (second.value, first.value, second.unit) == (5800000, 6400000, "€")
    assert source[second.start:second.end] == "€5.8 million"
    assert "February" in second.clause
    rows = _bind("We sent 820 notices in Q1 and 740 in Q2.", ("820 notices", "820"), ("740 notices", "740"))
    assert [row.value for row in rows] == [820, 740]


def test_price_and_volume_have_disjoint_spans_despite_overlapping_quotes():
    source = "The supplier charged £0.45 each on half a million units."
    price, volume = _bind(source, ("charged", "£0.45 each on half a million units"), ("units", "half a million"))
    assert (price.value, price.unit, volume.value) == (Fraction(45, 100), "£", 500000)
    assert price.end < volume.start and source[volume.start:volume.end] == "half a million"
    rate, = _bind("They withheld eight cents of every dollar collected.", ("withheld", "eight cents of every dollar"))
    assert (rate.unit, rate.value) == ("%", 8)
    assert normalize_numbers("Twenty-six of one hundred and five homes") == "26 of 105 homes"


def test_metric_can_straddle_its_value():
    result, = _bind("The airline operated 331 domestic flights.", ("operated domestic flights", "331"))
    assert result.value == 331


@pytest.mark.parametrize("tail,valid", [
    ("£80 for the remaining seven", True), ("£80 for the remaining seven months", True),
    ("£80 for the remaining six", False), ("£80 for the remaining seven days", False),
    ("interest of £80 for the remaining seven", False), ("£80 for the remaining seven contracts", False),
])
def test_only_a_complete_time_series_inherits_the_metric(tail, valid):
    source = f"Annual loan balance was £30 for the first five months and {tail}."
    if valid:
        rows = _bind(source, ("loan balance", "£30"), ("loan balance", "£80"), independent=True)
        assert [row.value for row in rows] == [30, 80]
    else:
        with pytest.raises(ValueError):
            _bind(source, ("loan balance", "£30"), ("loan balance", "£80"), independent=True)


@pytest.mark.parametrize("unit,quantity,label,valid", [
    ("months", "seven", "months", True), ("months", "seven", "quarters", False),
    ("months", "four", "months", False), ("quarters", "three", "quarters", True),
])
def test_remaining_duration_inherits_only_the_proven_time_unit(unit, quantity, label, valid):
    first = "five" if unit == "months" else "one"
    source = f"Annual balance was £30 for the first {first} {unit} and £80 for the remaining {quantity}."
    if valid:
        assert _bind(source, (label, quantity), independent=True)[0].unit == "number"
    else:
        with pytest.raises(ValueError):
            _bind(source, (label, quantity), independent=True)


@pytest.mark.parametrize("source,quote", [
    ("Costs were $9 million in May.", "$9"),
    ("Costs were -$9 million.", "$9 million"),
    ("Costs were $9 million.", "9 million"),
    ("Costs were $9 million.", "$10 million"),
    ("Costs were − $9 million.", "$9 million"),
    ("Costs were minus $9 million.", "$9 million"),
    ("Costs were $8 million against $9 million.", "$8 million against $9 million"),
    ("Costs were $9 million and $8 million in sales.", "$8 million"),
    ("Costs were £2.5m each on 12 orders.", "12"),
    ("Costs were $9 million and freight was $8 million.", "$8 million"),
    ("Costs were $9 million, freight $8 million.", "$8 million"),
    ("Costs were 8.3 million.", "3 million"),
    ("Costs were projected at $9 million.", "$9 million"),
    ("Costs were $9 million in Q1 and $9 million in Q2.", "$9 million"),
    ("Costs were half a million.", "a million"),
    ("Costs were twenty-five million.", "five million"),
    ("Costs were not $9 million.", "$9 million"),
    ("Costs were $9 million.", ""),
])
def test_no_unanchored_or_ambiguous_quantity(source, quote):
    with pytest.raises(ValueError):
        _bind(source, ("costs", quote))


def test_a_number_cannot_be_counted_twice_or_reassigned_to_a_new_subject():
    with pytest.raises(ValueError):
        _bind("Sales reached £4m.", ("sales", "£4m"), ("sales", "£4m"))
    with pytest.raises(ValueError):
        _bind("Sales reached £4m and commissions reached £2m.", ("sales", "£4m"), ("sales", "£2m"))
    with pytest.raises(ValueError):
        _bind("The estate collected $5 each on 300 leases.", ("leases", "$5 each on 300 leases"))


@pytest.mark.parametrize("source,period,expected", [
    ("In the second half of 2026, costs hit $22.", "second half", ("half", 4054)),
    ("Costs hit $22 and sales hit $60 in H1 2026.", "H1", ("half", 4053)),
    ("Costs hit $22 in the March quarter.", "March quarter", ("quarter", 1)),
    ("Costs hit $22 by June 30, 2026.", "by June 30", ("quarter", 8106)),
    ("Costs hit $22 on June 29.", "June 29", None),
    ("Costs hit $22 at the end of 2026.", "", ("year", 2026)),
    ("Costs hit $22 in May.", "May", ("month", 5)),
    ("Costs hit $22 in Q4 and $25 in Q1.", "Q4", ("quarter", 4)),
    ("Costs hit $22 in the first quarter of 2026.", "first quarter", ("quarter", 8105)),
    ("Costs hit $22 this year.", "this year", None),
])
def test_explicit_period_takes_precedence_over_shared_header(source, period, expected):
    row, = _bind(source, ("costs", "$22"))
    reading = Reading(fact_id="fact1", metric="costs", quantity="$22", period=period, status="actual")
    assert period_key(reading, row, source) == expected


@pytest.mark.parametrize("source,period", [
    ("Costs were $22 in Q2 and $25 in Q1.", "Q1"),
    ("Costs were $22 in Q2 2024 and $25 in Q2 2025.", "Q2 2025"),
    ("Costs were $22 in H2.", "H1"),
    ("Costs were $22 between Q1 and Q2.", "Q2"),
    ("Costs were $22 between 2025 and 2026.", "2026"),
])
def test_a_quote_cannot_override_a_different_row_date(source, period):
    row, = _bind(source, ("costs", "$22"))
    reading = Reading(fact_id="fact1", metric="costs", quantity="$22", period=period, status="actual")
    with pytest.raises(ValueError):
        period_key(reading, row, source)

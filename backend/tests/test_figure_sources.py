"""A source occurrence can be a value, a calendar label or one column of a series."""
from fractions import Fraction

import pytest

from app.services.figure_catalog import figures, masked
from app.services.quantity_units import source_quantities
from app.services.semantic_periods import required_periods, verify_paired_columns


def test_calendar_ranges_are_not_subtraction_or_two_free_operands():
    facts = {"fact1": "Two pumps worked April 1–9 inclusive and five for April 10–30."}
    catalog = figures(facts, "f")
    assert [(f.quote, f.value, f.unit) for f in catalog.values()] == [
        ("Two", 2, "number"), ("April 1–9", 9, "day"),
        ("five", 5, "number"), ("April 10–30", 21, "day"),
    ]
    assert masked(facts, catalog)["fact1"].endswith("and [f3:number] for [f4:day].")
    assert [f.quote for f in figures({"fact1": "July 2-13: sales of $14."}, "f").values()] == ["$14"]


def test_column_heading_governs_separate_sentences_and_preserves_equal_cells():
    facts = {"fact1": "Target 1 / 2 of arrivals. October / November respectively: returns 8 / 8.",
             "fact2": "There were 1,510 / 1,640 deliveries."}
    catalog = figures(facts, "f")
    assert [(f.column, f.value) for f in catalog.values()] == [
        (None, Fraction(1, 2)),
        ("October", 8), ("November", 8), ("October", 1510), ("November", 1640),
    ]
    assert masked(facts, catalog)["fact1"].endswith("returns [f2:number] / [f3:number].")
    single = figures({"fact1": "We processed 8 / 9 of requests."}, "f")
    assert len(single) == 1 and single["f1"].value == Fraction(8, 9)


def test_monthly_calculations_need_the_same_rows_in_each_month():
    facts = {"fact1": "Dec / Jan respectively: returns 8 / 8; deliveries 210 / 240.",
             "fact2": "Refunds were 8 / 8. There were 28 trading days."}
    periods = required_periods("I exit after two consecutive months below 5%.", 2, " ".join(facts.values()))
    catalog = figures(facts, "f")
    verify_paired_columns(periods, catalog, facts, [("f1", "f3"), ("f2", "f4")])
    for right in [("f6", "f4"), ("f2",), ("f2", "f3"), ("f2", "f7")]:
        with pytest.raises(ValueError):
            verify_paired_columns(periods, catalog, facts, [("f1", "f3"), right])
    with pytest.raises(ValueError):
        required_periods("I exit after two consecutive months below 5%.", 2, "July / September respectively: 2 / 3.")


def test_percentile_is_a_label_not_an_operand():
    rules = {"must1": "The 82nd percentile must not exceed 33 minutes. Use rank 0.82 times the sample size."}
    catalog = figures(rules, "c")
    assert [f.quote for f in catalog.values()] == ["33", "0.82"]
    assert "82nd percentile" in masked(rules, catalog)["must1"]


def test_minor_prices_use_unambiguous_currency_and_preserve_the_denominator():
    facts = {"fact1": "Suppliers charged 32.5 cents/kg.", "fact2": "Freight was $48."}
    catalog = figures(facts, "f")
    assert (catalog["f1"].quote, catalog["f1"].value) == ("32.5 cents", Fraction(13, 40))
    assert source_quantities(facts, catalog)["f1"].unit == "$/kg"
    with pytest.raises(ValueError):
        figures(dict(facts, fact3="Insurance was €13."), "f")


@pytest.mark.parametrize("duration,unit", [("fifteen-second", "second"), ("one-minute", "minute"),
                                           ("45-minute", "minute")])
def test_duration_is_distinct_from_a_count(duration, unit):
    facts = {"fact1": f"There were 540 {duration} slots."}
    catalog = figures(facts, "f")
    assert [f.quote for f in catalog.values()] == ["540", duration.split("-")[0]]
    assert source_quantities(facts, catalog)["f2"].unit == unit


@pytest.mark.parametrize("raw", [
    "March 9–1 inclusive", "April 3-31 inclusive", "August 1–3%", "1–6",
    "June / July respectively: 4 / 5 / 6", "21 cents/kg", "12thing", "17th unit",
    "January / February respectively: 5 / 10 million", "June 1–7 inclusive and June 8–30 exclusive",
    "January / February respectively: 1 / 2 of invoices", "June / June respectively: 7 / 9",
])
def test_ambiguous_source_still_fails_closed(raw):
    with pytest.raises(ValueError):
        figures({"fact1": raw}, "f")

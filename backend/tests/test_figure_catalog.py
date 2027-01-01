from fractions import Fraction

import pytest

from app.services.figure_catalog import figures, masked


def test_each_source_occurrence_owns_one_id_and_one_exact_quote():
    sources = {"fact1": "Q3 sales were $1.2m and purchases were $1.2m.",
               "fact2": "In Q4, 80 pieces cost £315 per crate. The fee rose 25 bps."}
    catalog = figures(sources, "f")
    assert [(ref, r.value, r.unit) for ref, r in catalog.items()] == [
        ("f1", 1200000, "$"), ("f2", 1200000, "$"), ("f3", 80, "number"),
        ("f4", 315, "£"), ("f5", Fraction(1, 4), "points")]
    assert catalog["f1"].start < catalog["f2"].start
    assert all(sources[r.key][r.start:r.end] == r.quote for r in catalog.values())
    assert masked(sources, catalog) == {
        "fact1": "Q3 sales were [f1:$] and purchases were [f2:$].",
        "fact2": "In Q4, [f3:number] pieces cost [f4:£] per crate. The fee rose [f5:points].",
    }
    with pytest.raises(ValueError):
        masked({**sources, "fact1": sources["fact1"].replace("$1.2m", "$1.3m")}, catalog)


@pytest.mark.parametrize("quote,ratio", [("one third", Fraction(1, 3)), ("three-fifths", Fraction(3, 5)),
                                         ("11/16", Fraction(11, 16)), ("1 / 7", Fraction(1, 7)),
                                         ("one quarter", Fraction(1, 4))])
def test_exact_fraction_does_not_expose_a_free_numerator_or_denominator(quote, ratio):
    sources = {"must1": "Multiply by four.", "break1": f"I leave above {quote} of invoices."}
    catalog = figures(sources, "c")
    assert list(catalog) == ["c1", "c2"] and catalog["c1"].value == 4
    assert (catalog["c2"].quote, catalog["c2"].value, catalog["c2"].unit) == (quote, ratio, "fraction")
    assert masked(sources, catalog)["break1"] == "I leave above [c2:fraction] of invoices."


def test_time_references_are_not_fractions():
    sources = {"fact1": "One quarter covered three months with growth of five percent."}
    catalog = figures(sources, "f")
    assert [r.quote for r in catalog.values()] == ["One", "three", "five percent"]
    assert masked(sources, catalog)["fact1"] == "[f1:number] quarter covered [f2:number] months with growth of [f3:%]."


@pytest.mark.parametrize("raw", [
    "$-23", "+12", "−45%", "-$70", "negative three", "(£15)", "2,00", "2.5.3", "2e4",
    "1/0", "1/3/4", "2.3/4", "€3/5", "$12%", "₹25", "USD 20", "20 cents", "3 trillion",
    "24% million", "£5bnk", "one hundred thousand million", "2 million percent",
    "9 [c2:%]", "[ f1 : $ ]", "5 [r1:number]", "9" * 60, "2 " * 80,
    "1 1/2", ".95", "£.63", "4‰", "2 000", "125⁄250", "2/3%", "₺4", "€2x",
])
def test_ambiguous_or_injected_quantities_are_not_silently_coerced(raw):
    with pytest.raises(ValueError):
        figures({"fact1": f"Total was {raw}."}, "f")


def test_minor_units_only_when_currency_is_bound_and_physical_weights_need_a_basis():
    limit = figures({"break1": "I'd sell above 2.75 cents."}, "c", currency="$")["c1"]
    assert (limit.quote, limit.unit, limit.value) == ("2.75 cents", "$", Fraction(11, 400))
    with pytest.raises(ValueError):
        figures({"break1": "I'd sell above 2.75 cents."}, "c", currency="£")
    with pytest.raises(ValueError):
        figures({"fact1": "It cost 30 pounds."}, "f")
    measures = figures({"fact1": "Shipped 200 pounds of goods.", "fact2": "Use 10 pounds per stone."}, "f")
    assert [q.value for q in measures.values()] == [200, 10]

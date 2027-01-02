from fractions import Fraction

import pytest

from app.services.figure_catalog import apply_denominations, figures, masked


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
    "1/0", "1/3/4", "2.3/4", "€3/5", "$12%", "₹25%", "USD $20", "20 cents", "3 trillion",
    "24% million", "£5bnk", "one hundred thousand million", "2 million percent",
    "9 [c2:%]", "[ f1 : $ ]", "5 [r1:number]", "9" * 60, "2 " * 80,
    "1 1/2", ".95", "£.63", "4‰", "2 000", "125⁄250", "2/3%", "₿4", "€2x",
    "CHF -23", "EUR 32%", "¥-14", "CAD 12 USD", "¥30x", "CAD 23x", "-CHF 14",
])
def test_ambiguous_or_injected_quantities_are_not_silently_coerced(raw):
    with pytest.raises(ValueError):
        figures({"fact1": f"Total was {raw}."}, "f")


@pytest.mark.parametrize("prefix", ["USD ", "JPY ", "CHF ", "GHS ", "¥", "₹", "₺"])
def test_currency_prefix_is_part_of_the_cited_amount(prefix):
    quote = f"{prefix}2.35 million"
    source = {"fact1": f"Collections totalled {quote}."}
    catalog = figures(source, "f")
    fig = catalog["f1"]
    assert (fig.quote, fig.unit, fig.value) == (quote, prefix.strip(), 2_350_000)
    assert masked(source, catalog)["fact1"] == f"Collections totalled [f1:{prefix.strip()}]."
    with pytest.raises(ValueError, match="Unsupported written currency"):
        figures({"break1": f"I sell below {quote}."}, "c")


def test_minor_units_only_when_currency_is_bound_and_physical_weights_need_a_basis():
    limit = figures({"break1": "I'd sell above 2.75 cents."}, "c", currency="$")["c1"]
    assert (limit.quote, limit.unit, limit.value) == ("2.75 cents", "$", Fraction(11, 400))
    with pytest.raises(ValueError):
        figures({"break1": "I'd sell above 2.75 cents."}, "c", currency="£")
    with pytest.raises(ValueError):
        figures({"fact1": "It cost 30 pounds."}, "f")
    measures = figures({"fact1": "Shipped 200 pounds of goods.", "fact2": "Use 10 pounds per stone."}, "f")
    assert [q.value for q in measures.values()] == [200, 10]


def test_list_scale_applies_only_to_the_cells_and_preserves_all_source_spans():
    sources = {
        "fact1": "The statement covered 12 months.",
        "fact2": ("In €m, balances at the preceding 31 December, 31 March and 30 June respectively: "
                  "loans outstanding 60, 82, 112; trade deposits 25, 37, 55."),
        "fact3": "The company opened 25 accounts.",
    }
    raw = figures(sources, "f")
    scaled = apply_denominations(raw, sources)
    assert [(f.value, f.unit) for f in scaled.values()] == [
        (12, "number"), (31, "number"), (31, "number"), (30, "number"),
        *((n * 10**6, "€") for n in (60, 82, 112, 25, 37, 55)), (25, "number"),
    ]
    assert raw == figures(sources, "f")
    assert list(raw) == list(scaled)
    for ref, f in scaled.items():
        original = raw[ref]
        assert (f.key, f.start, f.end, f.quote) == (original.key, original.start, original.end, original.quote)
    assert masked(sources, scaled)["fact2"].endswith(
        "loans outstanding [f5:€], [f6:€], [f7:€]; trade deposits [f8:€], [f9:€], [f10:€].")


@pytest.mark.parametrize("currency,scale,factor", [("£", "k", 1000), ("$", "bn", 10**9), ("€", "M", 10**6)])
def test_list_scale_preserves_exact_decimals_and_grouped_numbers(currency, scale, factor):
    sources = {"fact1": f"In {currency}{scale}, balances: deposits 0.25, 1,005."}
    scaled = apply_denominations(figures(sources, "f"), sources)
    assert [(f.unit, f.value) for f in scaled.values()] == [
        (currency, Fraction(factor, 4)), (currency, 1005 * factor)]


@pytest.mark.parametrize("source", [
    "In €m or £m, balances: loans 60, 82.",
    "In €m, balances in thousands: loans 60, 82.",
    "In €m, balances in bn: loans 60, 82.",
    "In €m, balances: loans 60, 82; deposits in dollars 25, 37.",
    "In €m, balances: loans 60, 82; deposits 25, 37, 55.",
    "In €m, balances: loans 60, 82; deposits 25, £37.",
    "In €m, balances: loans 60, 82; deposits 25, 37k.",
    "In €m, balances: loans 60, 82; growth 25%, 37%.",
    "In €m, balances: loans 60, 82; years 2022, 2023.",
    "In €m, balances: loans 60, 82; payment dates March 25, 30.",
    "In €m, balances: loans 60, 82; deposits at 31 March 25, 37.",
    "In €m, balances: loans 60, 82. Additional deposits 25, 37.",
    "In €m, balances: loans 60, 82 and deposits 25, 37.",
    "In €m, balances: loans 60, 82; 25, 37.",
    "In €m, balances: loans 60.",
])
def test_ambiguous_denominations_or_rows_reject_the_whole_list(source):
    sources = {"fact1": source}
    raw = figures(sources, "f")
    with pytest.raises(ValueError):
        apply_denominations(raw, sources)
    assert raw == figures(sources, "f")

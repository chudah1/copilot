"""Use original text and real fact IDs, never an already-cleaned table."""
from fractions import Fraction

import pytest

from app.services.alert_measurements import Measurement, Reading
from app.services.calculation_rules import references
from app.services.financial_tables import bind_table, detect_table


def _claims():
    facts = references(fact=(
        "The utility lists amounts in thousands of euros, in this order: generation fees, grid costs. "
        "Q1 2024: 1,230.75, 19. Q2 2024: 24, 24."
    ))
    readings = [Reading(fact_id=key, metric=metric, quantity=q, period=facts[key].split(":")[0], status="actual")
                for key, metric, q in [("fact3", "grid costs", "24"), ("fact2", "generation fees", "1,230.75"),
                                       ("fact3", "generation fees", "24"), ("fact2", "grid costs", "19")]]
    return Measurement(condition_id="break1", metric="net fees", threshold="€10", operator="<",
                       kind="level", cadence="quarter", count=1, calculation="sum", readings=readings), facts


def test_cells_share_units_but_not_identity_even_if_two_numbers_match():
    test, facts = _claims()
    assert detect_table(facts)
    cells, quotes = bind_table(test, facts, dict(facts))
    assert [v.value for v in cells] == [24000, Fraction(1230750), 24000, 19000]
    assert all(v.unit == "€" for v in cells)
    assert cells[0].start > cells[2].start
    for r, cell in zip(test.readings, cells, strict=True):
        text = facts[r.fact_id]
        assert text[cell.start:cell.end] == r.quantity
        assert quotes[r.fact_id] == facts["fact1"] + " " + text


def test_table_wide_parenthetical_units():
    test, facts = _claims()
    facts["fact1"] = "Columns (in thousands of euros): generation fees, grid costs."
    cells, _ = bind_table(test, facts, facts)
    assert cells[0].value == 24000 and cells[0].unit == "€"
    for ambiguous in ["generation fees (in thousands of euros), grid costs",
                      "generation fees, grid costs (in thousands of euros)"]:
        facts["fact1"] = f"Columns: {ambiguous}."
        with pytest.raises(ValueError):
            bind_table(test, facts, facts)


@pytest.mark.parametrize("declaration", ["in the order", "in this order,", "columns:"])
def test_column_order_independent_of_model_order_for_named_years(declaration):
    test, facts = _claims()
    facts["fact1"] = f"The accounts give values in billions of pounds, {declaration} grid costs, generation fees."
    facts["fact2"] = "Last full fiscal year: 19, 1,230.75."
    facts["fact3"] = "First half of that same year: 24, 24."
    for r in test.readings:
        r.period = facts[r.fact_id].split(":")[0]
    cells, _ = bind_table(test, facts, facts)
    assert cells[0].start < cells[2].start
    assert cells[1].value == 1230750000000 and cells[1].unit == "£"


@pytest.mark.parametrize("problem", [
    "missing_header", "forged_row", "omitted_cell", "duplicate_cell", "swapped_measure", "wrong_period",
    "wrong_amount", "forecast", "nonactual", "extra_row", "extra_cell", "missing_cell", "repeated_heading",
    "same_period", "new_currency", "new_scale", "missing_scale", "two_scales", "two_headings", "unlabelled",
])
def test_unsafe_tables_can_never_supply_a_partial_or_relabelled_amount(problem):
    test, facts = _claims()
    observed = dict(facts)
    if problem == "missing_header":
        del observed["fact1"]
    elif problem == "forged_row":
        observed["fact2"] = "Q1 2024: 91, 91."
    elif problem == "omitted_cell":
        test.readings.pop()
    elif problem == "duplicate_cell":
        test.readings[0].metric = "generation fees"
    elif problem == "swapped_measure":
        test.readings[1].metric, test.readings[3].metric = test.readings[3].metric, test.readings[1].metric
    elif problem == "wrong_period":
        test.readings[0].period = "Q2"
    elif problem == "wrong_amount":
        test.readings[1].quantity = "230.75"
    elif problem == "nonactual":
        test.readings[0].status = "forecast"
    else:
        if problem == "extra_row":
            facts["fact4"] = "Q3 2024: 19, 28."
        elif problem == "two_headings":
            facts["fact4"] = facts["fact1"]
        else:
            key, old, new = {
                "forecast": ("fact1", "utility", "utility forecast"),
                "extra_cell": ("fact3", "24, 24", "24, 24, 22"),
                "missing_cell": ("fact3", "24, 24", "24"),
                "same_period": ("fact3", "Q2", "Q1"),
                "new_currency": ("fact3", "24, 24", "$24, 24"),
                "new_scale": ("fact3", "24, 24", "24 billion, 24"),
                "repeated_heading": ("fact1", "grid costs", "generation fees"),
                "missing_scale": ("fact1", "in thousands of euros", "in local currency"),
                "two_scales": ("fact1", "euros", "euros and in millions of dollars"),
                "unlabelled": ("fact3", "Q2 2024:", ""),
            }[problem]
            facts[key] = facts[key].replace(old, new)
        observed = dict(facts)
    assert detect_table(facts)
    with pytest.raises(ValueError):
        bind_table(test, facts, observed)


def test_existing_single_series_and_narrative_amounts_are_not_rerouted():
    assert not detect_table(references(fact="Fees in millions of dollars: Q2 2024, -8; Q3 2024, 15."))
    assert not detect_table(references(fact="The order book rose. The group earned £20 million on fees."))
    assert not detect_table(references(fact="The new batch had 80 claims: 45 domestic, 35 international."))
    assert not detect_table(references(fact="Q2: 215 houses, 6 apartments."))
    assert not detect_table(references(fact="Q2: £23 million in revenue, £18 million of costs."))
    assert detect_table(references(fact="Q2: 83, 17. Q3: 62, 12."))


@pytest.mark.parametrize("aside", [
    "The order was reversed for the second row.", "The second row uses USD.",
    "All amounts are estimates.", "Figures for the last period are projections.",
    "These data have been withdrawn.", "This is only an illustration.",
])
def test_an_omitted_qualification_cannot_change_the_basis(aside):
    test, facts = _claims()
    with pytest.raises(ValueError):
        bind_table(test, {**facts, "fact4": aside}, facts)


@pytest.mark.parametrize("period", [
    "Q2 2024 (losses include 60 to be deducted)", "Q2 2024 pro-forma", "Q2 2024 unadjusted",
    "Previous year excluding one unit", "H1 and H2 2024", "Q2 2024 if volumes hold",
])
def test_row_label_must_be_only_a_reporting_period(period):
    test, facts = _claims()
    facts["fact3"] = f"{period}: 24, 24."
    for r in test.readings:
        if r.fact_id == "fact3":
            r.period = period
    with pytest.raises(ValueError):
        bind_table(test, facts, facts)


@pytest.mark.parametrize("qualifier", [
    "Hypothetical figures", "Figures before deduction of 60", "Figures net of an unknown adjustment",
    "Counterfactual figures", "Figures for one branch only", "Pro-forma figures", "Illustrative figures",
])
def test_qualification_in_shared_heading_is_not_an_actuals_statement(qualifier):
    test, facts = _claims()
    facts["fact1"] = facts["fact1"].replace("The utility lists amounts", qualifier)
    with pytest.raises(ValueError):
        bind_table(test, facts, facts)

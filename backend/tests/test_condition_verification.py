"""The classifier can cite real sentences but still draw the wrong conclusion."""
import json

import pytest

from app.services.ai_monitor import _parse_classification_response


def _measurement():
    return dict(condition_id="break1", metric="power output", threshold="3 million",
                operator="<", kind="level", cadence="quarter", count=2, readings=[
                    dict(fact_id="fact1", metric="generation", quantity="2,750 thousand",
                         period="June quarter", status="actual"),
                    dict(fact_id="fact1", metric="", quantity="2,900 thousand",
                         period="March quarter", status="actual"),
                ])


def _structured(measurement):
    return _parse_classification_response(
        json.dumps(dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                        trigger="decisive", condition_ids=["break1"], observation_ids=["fact1"],
                        measurement=measurement, analysis="Two reports missed the minimum.")),
        conditions=("Cheap renewable supply.", None,
                    "If power output is below 3 million MWh in two consecutive quarters, I sell."),
        event=("Wind generation was 2,750 thousand MWh in the June quarter, "
               "down from 2,900 thousand in the March quarter. Capacity rose 18%."),
    )


def test_cited_extraction_handles_different_units_and_two_values_in_one_fact():
    assert _structured(_measurement()).severity == "thesis_breaking"


def test_verbatim_quantity_can_include_the_physical_unit_and_repeated_metric():
    m = _measurement()
    m["threshold"] = "3 million MWh"
    m["readings"][0]["quantity"] = "2,750 thousand MWh"
    m["readings"][1]["metric"] = "generation"
    assert _structured(m).severity == "thesis_breaking"
    m["readings"][0]["quantity"] = "2,750 thousand kWh"
    assert _structured(m).severity == "warning"


def test_cited_physical_units_must_be_compatible():
    from app.services.alert_measurements import extract_measurement
    m = _measurement()
    m["threshold"] = "3 million MWh"
    m["readings"][0]["quantity"] = "2,750 thousand kW"
    with pytest.raises(ValueError, match="unit symbols"):
        extract_measurement(m, conditions={"break1": "power output below 3 million MWh"},
                            facts={"fact1": "Generation was 2,750 thousand kW in the June quarter."})


@pytest.mark.parametrize("bad", [
    {"quantity": "750 thousand"}, {"fact_id": "fact2"}, {"quantity": "2,750"},
    {"period": "April quarter"}, {"metric": "installed capacity"}, {"status": "forecast"},
])
def test_a_bad_measurement_cannot_justify_a_breach(bad):
    m = _measurement()
    m["readings"][0].update(bad)
    assert _structured(m).severity != "thesis_breaking"


def test_one_quantity_cannot_supply_two_periods_or_take_a_different_date():
    m = _measurement()
    m["readings"][1]["quantity"] = m["readings"][0]["quantity"]
    assert _structured(m).severity != "thesis_breaking"
    m["readings"][0]["quantity"] = "2,900 thousand"
    assert _structured(m).severity != "thesis_breaking"


@pytest.mark.parametrize("source,quote", [
    ("−12%", "12%"), ("-$5 million", "$5 million"), ("12m", "12"),
    ("1.5M USD", "1.5"), ("12.5%", "2.5%"),
])
def test_partial_numbers_are_not_grounded(source, quote):
    from app.services.alert_measurements import extract_measurement
    m = _measurement()
    m["readings"] = [dict(m["readings"][0], quantity=quote)]
    with pytest.raises(ValueError):
        extract_measurement(m, conditions={"break1": "power output below 3 million"},
                            facts={"fact1": f"June quarter generation was {source}."})


def _measured_result(stop, fact, *, condition_id="break1", **changes):
    measurement = dict(condition_id=condition_id, operator="<", threshold="13%", metric="yield",
                       kind="level", cadence="year", count=1, readings=[
                           dict(fact_id="fact1", metric="yield", quantity="11%", period="2027", status="actual")])
    measurement.update(changes)
    return _parse_classification_response(
        json.dumps(dict(scope="direct", stage="completed", basis="breach", trigger="decisive",
                        direction="threatens", condition_ids=[condition_id], observation_ids=["fact1"],
                        analysis="The threshold was breached.", measurement=measurement)),
        conditions=("Healthy returns.", "Yield must be at least 13%.", stop), event=fact)


@pytest.mark.parametrize("stop, fact, operator", [
    ("Yield above 13% ends my case.", "The 2027 yield was 11%.", "<"),
    ("2028 yield below 13% ends my case.", "The 2027 yield was 11%.", "<"),
    ("Yield below 13% ends my case.", "The 2027 yield is forecast at 11%.", "<"),
    ("Two consecutive years of yield below 13% end my case.", "The 2027 yield was 11%.", "<"),
    ("Wholesale yield below 13% ends my case.", "The 2027 retail yield was 11%.", "<"),
])
def test_extraction_does_not_bypass_the_source(stop, fact, operator):
    result = _measured_result(stop, fact, operator=operator)
    assert result.severity != "thesis_breaking"
    assert "threshold was breached" not in result.analysis


def test_an_unrecognised_comparison_is_not_a_contradiction():
    result = _measured_result("A yield south of 13% would end my case.", "The 2027 yield was 11%.")
    assert result.severity == "thesis_breaking"


@pytest.mark.parametrize("metric,fact", [
    ("wholesale yield", "Wholesale yield rose from 11% to 21% in 2027."),
    ("wholesale yield", "Wholesale yield fell by 11% to 21% in 2027."),
    ("retail yield", "Retail yield was 11% in 2027."),
])
def test_reject_past_level_delta_or_sibling_segment(metric, fact):
    result = _measured_result("Wholesale yield below 13% ends my case.", fact,
                              metric="wholesale yield", readings=[
                                  dict(fact_id="fact1", metric=metric, quantity="11%", period="2027", status="actual")])
    assert result.severity == "warning"


@pytest.mark.parametrize("continuation,urgent", [
    ("12% in Q2 2026", False), ("churn was 12% in Q2 2024", False), ("12% in Q2 2024", True),
])
def test_ground_full_dates_and_implied_subjects(continuation, urgent):
    result = _measured_result("Two consecutive quarters with yield below 13% end my case.",
                              f"Yield was 11% in Q1 2024 and {continuation}.",
                              count=2, cadence="quarter", readings=[
                                  dict(fact_id="fact1", metric="yield", quantity="11%", period="Q1", status="actual"),
                                  dict(fact_id="fact1", metric="", quantity="12%", period="Q2", status="actual")])
    assert (result.severity == "thesis_breaking") == urgent


@pytest.mark.parametrize("actual,urgent", [("11%", True), ("14%", False)])
def test_period_intro_and_source_comparator_override_the_model_operator(actual, urgent):
    result = _measured_result("Annual yield below 13% ends my case.",
                              f"For 2027, yield was {actual}.", operator=">=",
                              readings=[dict(fact_id="fact1", metric="yield", quantity=actual,
                                             period="2027", status="actual")])
    assert (result.severity == "thesis_breaking") == urgent


@pytest.mark.parametrize("prior,urgent", [("18%", True), ("8%", False)])
def test_relative_comparison_uses_the_cited_prior_value(prior, urgent):
    result = _measured_result("I sell if yield is below the previous year.",
                              f"Yield was 11% in 2027 versus {prior} in 2026.",
                              threshold="the previous year", readings=[
                                  dict(fact_id="fact1", metric="yield", quantity=amount, period=date, status="actual")
                                  for amount, date in [("11%", "2027"), (prior, "2026")]])
    assert (result.severity == "thesis_breaking") == urgent


def test_do_not_let_the_model_invert_a_stricter_exit_test():
    result = _measured_result("I sell when yield falls below 9%.", "The 2027 yield was 11%.",
                              condition_id="must1", operator=">=")
    assert result.severity != "thesis_breaking"


def test_an_unknown_comparison_cannot_waive_known_period_requirements():
    for stop, fact in [
        ("Annual yield below 13% ends my case.", "Q2 2027 yield was 11%."),
        ("Two consecutive years of yield south of 13% end my case.", "The 2027 yield was 11%."),
    ]:
        assert _measured_result(stop, fact).severity != "thesis_breaking"
    assert _measured_result("Two years below 13% on that measure end my case.",
                            "The 2027 yield was 11%.", condition_id="must1",
                            operator=">=").severity != "thesis_breaking"


def test_a_level_is_not_a_decline():
    result = _measured_result("An annual decline of 13% or more in yield breaks the case.",
                              "The 2027 yield rose 18%.", operator=">=",
                              readings=[dict(fact_id="fact1", metric="yield", quantity="18%",
                                             period="2027", status="actual")])
    assert result.severity != "thesis_breaking"


def _classify(must, stop, facts, *, ids=("must1", "break1"), trigger="decisive", ticker=None):
    reply = dict(basis="breach", scope="direct", stage="completed", direction="threatens",
                 trigger=trigger, condition_ids=list(ids),
                 observation_ids=[f"fact{i+1}" for i in range(len(facts))],
                 analysis="The exit test was met.")
    return _parse_classification_response(
        json.dumps(reply), conditions=("I rely on sustainable demand.", must, stop), event=" ".join(facts), ticker=ticker,
    )


@pytest.mark.parametrize("facts,urgent", [
    (["Returns rose 14% in Q2 after a 9% increase in Q1."], False),
    (["Returns rose 14% in Q2.", "Returns rose 13% in Q2."], False),
    (["Returns rose 14% in Q1.", "Returns rose 13% in Q3."], False),
    (["Returns rose 14% in Q1.", "Returns are forecast to rise 13% in Q2."], False),
    (["Returns rose 14% in Q1.", "Returns rose 10% in Q2."], False),
    (["Returns rose 14% in Q1.", "Returns rose 13% in Q2."], True),
    (["Returns rose 14% in Q2 after a 13% increase in Q1."], True),
])
def test_check_every_period_even_when_the_model_only_cites_a_broader_target(facts, urgent):
    result = _classify("Returns should fall each quarter.",
                       "I'm out if returns rise more than 10% for two consecutive quarters.",
                       facts, ids=("must1",), trigger="target")
    assert result.severity == ("thesis_breaking" if urgent else "warning")
    if not urgent:
        assert "exit test was met" not in result.analysis


@pytest.mark.parametrize("fact,urgent", [
    ("Annual wholesale margin was 18.1%, versus 25% last year.", True),
    ("Annual wholesale margin was 20%.", False),
    ("Annual wholesale margin was 23% after 18% last year.", False),
    ("Annual retail margin was 18%.", False),
    ("Quarterly wholesale margin was 18%.", False),
    ("Annual wholesale margin fell by 18 percentage points.", False),
    ("Annual wholesale margin is projected at 18%.", False),
])
def test_match_the_actual_metric_period_and_unit(fact, urgent):
    result = _classify("Wholesale margin must be at least 20%.",
                       "One full year below 20% on that metric ends my case.", [fact])
    assert result.severity == ("thesis_breaking" if urgent else "warning")


def test_one_period_is_not_in_itself_a_decisive_trigger():
    result = _classify("Operating margin must exceed 20% for one quarter.",
                       "Losing the licence ends my case.", ["Quarterly operating margin was 13%."],
                       ids=("must1",), trigger="target")
    assert result.severity == "warning"


@pytest.mark.parametrize("actual,urgent", [("13%", True), ("12%", False)])
def test_forbidden_decline_is_not_a_minimum_growth_requirement(actual, urgent):
    reply = dict(scope="direct", stage="completed", basis="breach", trigger="decisive",
                 direction="threatens", condition_ids=["must1", "break1"], observation_ids=["fact1"],
                 analysis="The threshold was reached.",
                 measurement=dict(condition_id="must1", metric="Sales", threshold="13%", operator=">=",
                                  kind="decrease", cadence="year", count=1, readings=[
                                      dict(fact_id="fact1", metric="Sales", quantity=actual,
                                           period="full year", status="actual")]))
    result = _parse_classification_response(json.dumps(reply),
        conditions=("Volume is stable.", "Sales must not fall by 13% or more for the full year.",
                    "That decline is my exit point."), event=f"Sales fell {actual} for the full year.")
    assert (result.severity == "thesis_breaking") == urgent


def test_do_not_allow_an_unrelated_citation_to_convert_an_ordinary_miss():
    result = _classify("Operating margin must exceed 20%.",
                       "Losing the largest customer ends my case.", ["Operating margin was 19%."])
    assert result.severity == "warning"
    assert _classify("The company must keep its banking licence.",
                     "I would reassess if loan losses rose.", ["The regulator revoked the banking licence."],
                     ids=("must1",), trigger="target").severity == "thesis_breaking"


@pytest.mark.parametrize("value,urgent", [("fell 7%", True), ("rose 7%", False), ("fell 3%", False)])
def test_decline_is_a_signed_change_not_a_level(value, urgent):
    result = _classify("Export volume should keep rising.",
                       "An annual decline of 6% or more in export volume ends my case.",
                       [f"Export volume {value} for the full year."])
    assert result.severity == ("thesis_breaking" if urgent else "warning")


@pytest.mark.parametrize("fact", [
    "Operating margin fell 1%.", "Operating margin may fall to 7%.",
    "Operating margin did not fall below 7%.", "Operating margin was not under 7%.",
    "Retail operating margin was 9%, while wholesale operating margin was 28%.",
])
def test_not_a_reported_level(fact):
    result = _classify("Wholesale operating margin stays above 20%.",
                       "Wholesale operating margin below 20% ends my case.", [fact.replace(
                           "Operating margin", "Wholesale operating margin")])
    assert result.severity == "warning"


def test_same_number_does_not_mean_same_metric():
    result = _classify("Operating margin must be above 20%.",
                       "Customer retention below 20% ends my case.", ["Operating margin was 19%."])
    assert result.severity == "warning"


def test_two_distinct_annual_observations():
    case = ("Exports should grow.", "Two consecutive years with exports below £8 million end my case.")
    assert _classify(*case, ["Exports were £7 million in 2024.", "Exports were £6 million in 2025."]).severity == "thesis_breaking"
    assert _classify(*case, ["Exports were £7 million in 2024.", "Exports were $6 million in 2025."]).severity == "warning"


@pytest.mark.parametrize("threshold,amount", [
    ("20 pence", "10 cents"), ("20", "10 euro cents"), ("20", "10 CAD"),
    ("20", "ZZ$10"), ("TRY 20", "try 10"), ("20 dollars", "10 cents"),
    ("€20", "€10 cents"), ("CAD 20", "CAD 10 USD"), ("$20", "CAD $10"),
])
def test_direct_checks_cannot_ignore_currency_qualifiers(threshold, amount):
    result = _classify("Packaging costs are stable.", f"Packaging costs below {threshold}.",
                       [f"Packaging costs were {amount}."], ids=("break1",))
    assert result.severity == "warning"


def test_direct_checks_still_accept_complete_currency_designators():
    result = _classify("Packaging costs are stable.", "Packaging costs below CAD 20.",
                       ["Packaging costs were C$10."], ids=("break1",))
    assert result.severity == "thesis_breaking"


def test_measurements_stay_with_their_own_clause_and_year():
    case = ("Sales grow.", "UK sales below 12 million in 2027 end my case.")
    assert _classify(*case, ["In 2027 UK sales were 11 million and overseas sales were 14 million."]).severity == "thesis_breaking"
    assert _classify(*case, ["In 2027 overseas sales were 11 million and UK sales were 14 million."]).severity == "warning"
    assert _classify(*case, ["UK sales were 11 million in 2026."]).severity == "warning"


def test_unparsed_duration_is_not_evidence_of_completion():
    result = _classify("Sales remain resilient.", "If sales declined 10% for two quarters in a row, the case fails.",
                       ["Sales declined 11% this quarter."], ids=("must1",))
    assert result.severity == "warning"


@pytest.mark.parametrize("outcome,urgent", [
    ("for a net gain of 280", True), ("for a net gain of 310", False),
    ("during the fiscal year", False), ("for a gross gain of 280", False),
])
def test_only_use_a_reported_net_total(outcome, urgent):
    result = _classify("We need at least 300 net UK subscribers per year.",
                       "Fewer than 300 net UK subscribers in a year and I would exit.",
                       [f"This fiscal year we signed 420 UK subscribers and lost 140, {outcome}."])
    assert result.severity == ("thesis_breaking" if urgent else "warning")


@pytest.mark.parametrize("actual,urgent", [
    ("September inventory showed 9 days of supplies at rural clinics.", True),
    ("August inventory showed 9 days of supplies at rural clinics.", False),
    ("September inventory showed 9 days of supplies at urban clinics.", False),
    ("September inventory showed 4 days of supplies at rural clinics.", False),
])
def test_restatement_preserves_the_original_scope_and_deadline(actual, urgent):
    result = _classify("In September rural clinics must hold no more than 6 days of supplies.",
                       "If they have more than 6 days of supplies at that deadline, I am out.", [actual])
    assert result.severity == ("thesis_breaking" if urgent else "warning")


def test_ignore_personal_consequence_after_the_condition():
    result = _classify("Defects should stay rare.",
                       "If the quarterly defect rate goes over 2%, I will exit, even if demand rose.",
                       ["Last quarter we shipped 1200 units and recorded a 3% defect rate."])
    assert result.severity == "thesis_breaking"
    result = _classify("Annual servicing fees stay low.",
                       "More than 45 basis points of assets in servicing fees over a year would change my view.",
                       ["For the year servicing fees represented 50 basis points of assets."])
    assert result.severity == "thesis_breaking"


def test_inherited_measure_does_not_require_repeating_the_issuer():
    args = ("EXM’s annual wholesale margin holds at 30% or better.",
            "One full year below 30% on that measure ends my case.")
    assert _classify(*args, ["Annual wholesale margin was 27%."], ticker="EXM").severity == "thesis_breaking"
    assert _classify(*args, ["Annual retail margin was 27%."], ticker="EXM").severity == "warning"


@pytest.mark.parametrize("deadline,observation,met", [
    ("Q3", "Q1", False), ("Q3", "the third quarter", True),
    ("2028", "2027, compared with 18% in 2028", False),
    ("2028", "2028, compared with 18% in 2027", True),
    ("May", "May", True), ("May", "June", False),
])
def test_date_belongs_to_the_measured_value(deadline, observation, met):
    result = _classify("Margins stay healthy.", f"Margin below 12% in {deadline} ends my case.",
                       [f"Margin was 8% in {observation}."])
    assert result.severity == ("thesis_breaking" if met else "warning")

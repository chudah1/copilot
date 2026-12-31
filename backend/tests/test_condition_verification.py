"""The classifier can cite real sentences but still draw the wrong conclusion."""
import json

import pytest

from app.services.ai_monitor import _parse_classification_response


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

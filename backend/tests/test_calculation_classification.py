"""Exercise composed exit checks through the shared provider boundary."""
import json

import pytest

from app.services.ai_monitor import _parse_classification_response
from app.schemas.calculation import CalculationReceipt


@pytest.mark.parametrize("operation", ["percentage", "divide"])
@pytest.mark.parametrize("connector,previous,trigger,scope,expected", [
    ("respectively", "Q4 2026", "decisive", "direct", True),
    ("respectively", "Q3 2026", "decisive", "direct", False),
    ("in reverse order", "Q4 2026", "decisive", "direct", False),
    ("respectively", "Q4 2026", "review", "direct", False),
    ("respectively", "Q4 2026", "decisive", "industry_proxy", False),
])
def test_two_reported_shares_require_independent_exit_and_source_proof(connector, previous, trigger, scope, expected, operation):
    terms = ("I hold for disciplined costs.", "Quarterly warranty costs stay at or below 12% of sales.",
             "I exit if that share exceeds 12% in two consecutive quarters.")
    news = (f"Warranty costs of $36 million on sales of $240 million for Q1 2027. "
            f"The prior table showed $33 million and $220 million, {connector}, for {previous}.")
    rows = [(1, "warranty costs", "$36 million", "Q1 2027"), (1, "sales", "$240 million", "Q1 2027"),
            (2, "$33 million", "$33 million", previous), (2, "$220 million", "$220 million", previous)]
    payload = dict(scope=scope, basis="breach", direction="threatens", stage="completed",
                   condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2"],
                   trigger=trigger, analysis="Costs exceeded the limit.", measurement=dict(
                       condition_id="must1", metric=terms[1], threshold="12%", operator="<=",
                       cadence="quarter", kind="level", count=2, calculation="ratio",
                       readings=[dict(fact_id=f"fact{i}", quantity=q, metric=m, period=p, status="actual")
                                 for i, m, q, p in rows]),
                   plan=dict(steps=[dict(operation=operation, inputs=refs)
                                    for refs in [["r1", "r2"], ["r3", "r4"]]], outputs=["s1", "s2"]))
    result = _parse_classification_response(json.dumps(payload), conditions=terms, event=news)
    assert (result.severity == "thesis_breaking") == expected
    if expected:
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.results == ["15", "15"] and receipt.operator == ">"
        assert all(r.quote in news for r in receipt.inputs)
        if operation == "divide":
            assert "15%" in result.analysis and "12%" in result.analysis
        payload["measurement"]["readings"][2]["metric"] = "foreign contract liabilities"
        assert _parse_classification_response(
            json.dumps(payload), conditions=terms, event=news
        ).calculation is None
    else:
        assert result.calculation is None


def test_display_verified_average_not_the_model_sum():
    conditions = ("I want repeat orders.", "Average repeat orders must stay at least 12%.",
                  "I exit on a two-quarter average below 12%.")
    event = "Repeat orders were 9% in Q4 2026. Repeat orders were 13% in Q1 2027."
    raw = dict(basis="breach", direction="threatens", scope="direct", stage="completed", trigger="decisive",
               analysis="Repeat orders totalled 22%.", condition_ids=["must1", "break1"],
               observation_ids=["fact1", "fact2"], plan=dict(steps=[dict(operation="add", inputs=["r1", "r2"])],
                                                           outputs=["s1"]),
               measurement=dict(condition_id="must1", metric="average repeat orders", threshold="12%", operator=">=",
                                kind="level", count=2, cadence="quarter", calculation="sum",
                                readings=[dict(fact_id=f"fact{i}", metric="repeat orders", quantity=q, period=p,
                                               status="actual") for i, q, p in [(1,"9%","Q4 2026"), (2,"13%","Q1 2027")]]))
    result = _parse_classification_response(json.dumps(raw), conditions=conditions, event=event)
    assert result.severity == "thesis_breaking"
    assert "11%" in result.analysis and "average" in result.analysis and "22%" not in result.analysis


@pytest.mark.parametrize("operation", ["points", "subtract"])
@pytest.mark.parametrize("peer,rate,expected", [
    ("regional peer index", "8%", True),
    ("regional peer index", "7%", False),
    ("regional peer index", "1%", False),
    ("national peer index", "8%", False),
])
def test_two_rates_with_one_shared_measure_are_a_spread_not_two_levels(peer, rate, expected, operation):
    terms = ("A durable business.", "Quarterly export growth should track the regional peer index.",
             "I exit if Atlas trails that index by more than 5 percentage points in a quarter.")
    event = f"Q4 2026 export growth was 2% for Atlas and {rate} for its {peer}."
    raw = dict(basis="breach", direction="threatens", stage="completed", scope="direct", trigger="decisive",
               condition_ids=["must1", "break1"], observation_ids=["fact1"], analysis="The gap was 99 points.",
               plan=dict(steps=[dict(operation="points", inputs=["r1", "r2"])], outputs=["s1"]),
               measurement=dict(condition_id="break1", metric="Quarterly export growth", threshold="5 percentage points",
                                operator=">=", kind="level", cadence="quarter", count=1, calculation="direct",
                                readings=[dict(fact_id="fact1", metric="export growth", quantity=q, period="Q4 2026",
                                               status="actual") for q in ["2%", rate]]))
    if operation == "subtract":
        reading = raw["measurement"]["readings"]
        reading[1]["metric"] = peer
        reading.reverse()
        raw["measurement"].update(operator=">", kind="decrease")
        raw["plan"]["steps"][0]["operation"] = operation
    result = _parse_classification_response(json.dumps(raw), conditions=terms, event=event)
    assert bool(result.calculation) == expected
    if expected:
        assert result.calculation["results"] == ["6"] and result.calculation["operator"] == ">"
        assert "99" not in result.analysis

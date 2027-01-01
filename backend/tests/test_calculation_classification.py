"""Exercise composed exit checks through the shared provider boundary."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.ai_monitor import _parse_classification_response, classify_event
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


def _average_case():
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
    return conditions, event, raw


@pytest.mark.parametrize("calculation", ["direct", "change"])
@pytest.mark.parametrize("heading,second,expected", [
    ("For the fiscal year", "", True),
    ("For the fiscal year", " last year", False),
    ("For the fiscal year", " in Q2", False),
    ("For the fiscal year", " in FY25", False),
    ("For the fiscal year", " in 2Q", False),
    ("For the fiscal year", " in 2025", False),
    ("For the fiscal year", " next year", False),
    ("For the fiscal year", " in the prior period", False),
    ("", "", False),
])
def test_single_reporting_heading_does_not_prove_chronology(heading, second, expected, calculation):
    terms = ("Operations should fund purchases.", "Net proceeds equal receipts less purchases.",
             "I exit if annual net proceeds fall below $60.")
    event = f"{heading}, receipts were $120 and purchases were $75{second}."
    reply = dict(basis="breach", stage="completed", scope="direct", direction="threatens",
                 trigger="decisive", condition_ids=["must1", "break1"], observation_ids=["fact1"],
                 analysis="Net proceeds fell.", measurement=dict(
                     condition_id="break1", metric="net proceeds", threshold="$60", operator="<",
                     cadence="year", kind="level", count=1, calculation=calculation,
                     readings=[dict(fact_id="fact1", metric=m, quantity=q, period=heading, status="actual")
                               for m, q in [("receipts", "$120"), ("purchases", "$75")]]),
                 plan=dict(steps=[dict(operation="subtract", inputs=["r1", "r2"])], outputs=["s1"]))
    result = _parse_classification_response(json.dumps(reply), conditions=terms, event=event)
    assert bool(result.calculation) == expected
    if expected:
        assert result.calculation["results"] == ["45"]


@pytest.mark.parametrize("link,month,expected", [
    ("for those parcels", "June", True),
    ("for those parcels", "June", "target"),
    ("for those parcels", "June", "budget"),
    ("for those parcels", "March", False),
    ("for other parcels", "June", False),
    ("for those completed returns", "June", False),
    ("for those parcels and other shipments", "June", False),
    ("excluding fees for those parcels", "June", False),
    ("for other parcels; taxes were unavailable for those parcels", "June", False),
    ("for those parcels last year", "June", False),
    ("for those parcels and 90 other shipments", "June", False),
])
def test_ratio_requires_explicit_link_to_named_period(link, month, expected):
    terms = ("We depend on pricing.", "Delivery fees divided by completed parcels must exceed $3.",
             "I sell if delivery fees per completed parcel are below $3 in any June quarter.")
    date = f"quarter ended {month} 30"
    event = f"We had 150 completed parcels in the {date}. Delivery fees were $300 {link}."
    if expected == "target":
        event = event.replace("We had", "The target was")
    if expected == "budget":
        event = event.replace("Delivery fees", "Budgeted delivery fees")
    reply = dict(basis="breach", stage="completed", scope="direct", direction="threatens",
                 trigger="decisive", condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2"],
                 analysis="Fees fell.", measurement=dict(
                     condition_id="break1", metric="delivery fees per completed parcel", threshold="$3", operator="<",
                     cadence="quarter", kind="level", count=1, calculation="ratio",
                     readings=[dict(fact_id=f"fact{i}", metric=m, quantity=q, period=date, status="actual")
                               for i, m, q in [(2, "Delivery fees", "$300"), (1, "completed parcels", "150")]]),
                 plan=dict(steps=[dict(operation="divide", inputs=["r1", "r2"])], outputs=["s1"]))
    result = _parse_classification_response(json.dumps(reply), conditions=terms, event=event)
    assert bool(result.calculation) == (expected is True)
    if expected is True:
        assert result.calculation["results"] == ["2"]
        assert all(r["quote"] in event for r in result.calculation["inputs"])


def test_display_verified_average_not_the_model_sum():
    conditions, event, raw = _average_case()
    result = _parse_classification_response(json.dumps(raw), conditions=conditions, event=event)
    assert result.severity == "thesis_breaking"
    assert "11%" in result.analysis and "average" in result.analysis and "22%" not in result.analysis


@pytest.mark.parametrize("mode", ["valid", "missing", "duplicate", "made_up", "bad_ref", "override", "timeout",
                                  "uncited", "forecast", "pending"])
async def test_repair_only_rewires_a_grounded_plan_once(monkeypatch, mode):
    conditions, event, raw = _average_case()
    repaired = dict(plan=raw["plan"], additional_readings=[])
    raw["plan"] = dict(steps=[dict(operation="add", inputs=["r1", "r3"])], outputs=["s1"])
    if mode in {"missing", "made_up", "duplicate"}:
        raw["plan"] = repaired["plan"]
        if mode == "duplicate":
            raw["plan"] = dict(steps=[dict(operation="add", inputs=["r1", "r1"])], outputs=["s1"])
        missing = raw["measurement"]["readings"].pop()
        if mode == "made_up":
            missing["quantity"] = "4%"
        repaired["additional_readings"] = [missing]
    if mode == "bad_ref":
        repaired["plan"] = raw["plan"]
    if mode == "override":
        repaired["condition_ids"] = ["must1"]
    if mode == "uncited":
        raw["observation_ids"] = ["fact404"]
    if mode == "forecast":
        raw["measurement"]["readings"][0]["status"] = "forecast"
    if mode == "pending":
        raw["stage"] = "pending"

    def reply(data):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(data)))])

    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "test")
    client = MagicMock()
    create = client.chat.completions.create = AsyncMock(side_effect=[
        reply(raw), TimeoutError() if mode == "timeout" else reply(repaired)])
    with patch("openai.AsyncOpenAI", return_value=client), patch("app.services.ai_monitor.anthropic.AsyncAnthropic") as fallback:
        result = await classify_event(*conditions, None, event)
        fallback.assert_not_called()
    assert create.await_count == (1 if mode in {"uncited", "forecast", "pending"} else 2)
    if mode in {"valid", "missing"}:
        request = create.await_args.kwargs
        assert "invalid_reference" in request["messages"][-1]["content"]
        assert result.severity == "thesis_breaking" and result.calculation["results"] == ["11"]
        assert "11%" in result.analysis and "22%" not in result.analysis
    else:
        assert result.severity != "thesis_breaking" and result.calculation is None


@pytest.mark.parametrize("exit_metric,month,operator,expected", [
    ("delivery fees", "June", "<", True), ("delivery fees", "March", "<", False),
    ("net delivery fees", "June", "<", False), ("delivery fees", "June", "<=", False),
])
def test_explicit_exit_comparator_requires_equivalent_target(exit_metric, month, operator, expected):
    terms = ("Pricing matters.", "June quarter delivery fees divided by completed parcels must be at least $3.",
             f"I sell if {exit_metric} per completed parcel are below $3 in any {month} quarter.")
    date = "quarter ended June 30"
    event = f"We had 150 completed parcels in the {date}. Delivery fees were $300 for those parcels."
    reply = dict(basis="breach", stage="completed", scope="direct", direction="threatens",
                 trigger="decisive", condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2"],
                 analysis="Fees fell.", measurement=dict(
                     condition_id="must1", metric="delivery fees divided by completed parcels",
                     threshold="$3", operator=operator, cadence="quarter", kind="level", count=1, calculation="ratio",
                     readings=[dict(fact_id=f"fact{i}", metric=m, quantity=q, period=date, status="actual")
                               for i, m, q in [(2, "Delivery fees", "$300"), (1, "completed parcels", "150")]]),
                 plan=dict(steps=[dict(operation="divide", inputs=["r1", "r2"])], outputs=["s1"]))
    result = _parse_classification_response(json.dumps(reply), conditions=terms, event=event)
    assert bool(result.calculation) == expected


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

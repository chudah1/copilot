import json
from unittest.mock import AsyncMock

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services import ai_monitor


def formula(*steps):
    return {"steps": [{"operation": op, "inputs": refs} for op, *refs in (s.split() for s in steps)],
            "outputs": [f"s{len(steps)}"]}


def comparison():
    conditions = ("Customers keep their orders.",
                  "Compare the share of orders returned in the six weeks after launch with the six weeks before.",
                  "I sell on a rise of more than 80 basis points in the return share.")
    event = ("In the six weeks before launch, 24 of 600 orders were returned. "
             "In the six weeks after launch, 31 of 625 orders were returned.")
    # Proposed plan lists current first; the independent reader sees source order.
    readings = [dict(fact_id=key, period=label, quantity=q, metric="orders", status="actual")
                for key, label, quantities in [("fact2", "six weeks after launch", ["31", "625"]),
                                               ("fact1", "six weeks before launch", ["24", "600"])]
                for q in quantities]
    raw = dict(basis="breach", direction="threatens", stage="completed", scope="direct", trigger="decisive",
               condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2"], analysis="99%",
               plan=formula("divide r1 r2", "divide r3 r4", "points s1 s2"),
               measurement=dict(condition_id="break1", metric="return share", threshold="80 basis points",
                                operator=">", kind="increase", cadence="other", count=1, calculation="ratio",
                                readings=readings))
    return raw, dict(conditions=conditions, event=event)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["agree", "disagree", "missing", "extra", "timeout"])
async def test_blind_reconstruction_cannot_change_source_or_decision(monkeypatch, mode):
    raw, context = comparison()
    reply = {"plan": formula("percentage r1 r2", "percentage r3 r4", "points s2 s1")}
    if mode == "disagree":
        reply["plan"] = raw["plan"]
    if mode == "missing":
        reply["plan"] = None
    if mode == "extra":
        reply["threshold"] = "0"
    call = AsyncMock(side_effect=[TimeoutError() if mode == "timeout" else json.dumps(reply)])
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), context)
    call.assert_awaited_once()
    prompt = call.await_args.args[2]
    assert all(s not in prompt for s in ["24", "600", "31", "625", "99%", "divide", "threatens"])
    assert "[r1:number] of [r2:number]" in prompt
    if mode == "agree":
        assert result.severity == "thesis_breaking" and "99%" not in result.analysis
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.unit == "points" and receipt.results == ["0.96"]
        assert receipt.inputs[0].quantity == "31"
    else:
        assert result.severity == "warning" and result.calculation is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [
    "exact", "wrong_operator", "forecast", "invalid_source", "omitted", "different_window",
    "not_decisive", "multiple_exits", "wrong_period", "reversed", "zero_base",
    "year_like", "written", "review", "warning",
])
async def test_reject_bad_evidence_or_non_breach_before_requesting_confirmation(monkeypatch, mode):
    raw, ctx = comparison()
    test = raw["measurement"]
    if mode in {"exact", "zero_base"}:
        pos, val = (0, "30") if mode == "exact" else (1, "0")
        row = test["readings"][pos]
        ctx["event"] = ctx["event"].replace(row["quantity"], val)
        row["quantity"] = val
    elif mode == "wrong_operator":
        test["operator"] = "<"
    elif mode == "forecast":
        test["readings"][1]["status"] = "forecast"
    elif mode == "invalid_source":
        test["readings"][0]["quantity"] = "99"
    elif mode in {"omitted", "year_like", "written"}:
        missing = {"omitted": "25", "year_like": "1999", "written": "twenty"}[mode]
        ctx["event"] += f" Another {missing} orders were excluded."
    elif mode == "different_window":
        ctx["event"] = ctx["event"].replace("six weeks after", "seven weeks after")
    elif mode == "not_decisive":
        raw["trigger"] = "target"
    elif mode == "multiple_exits":
        why, must, stop = ctx["conditions"]
        ctx["conditions"] = (why, must, stop + " I also sell below 200 orders.")
    elif mode in {"review", "warning"}:
        why, must, stop = ctx["conditions"]
        ctx["conditions"] = (why, must, stop.replace("I sell", "I review" if mode == "review" else "Only a warning"))
    elif mode == "wrong_period":
        test["readings"][0]["period"] = "six weeks before"
    elif mode == "reversed":
        raw["plan"]["steps"][-1]["inputs"].reverse()
    call = AsyncMock()
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    call.assert_not_called()
    assert result.calculation is None and result.severity != "thesis_breaking"


@pytest.mark.parametrize("unit,eligible", [("litres", True), ("gallons", False)])
def test_applied_fraction_requires_matching_physical_units(unit, eligible):
    raw, _ = comparison()
    terms = ("Capacity matters.", "Accepted production must be at least 900 litres each quarter.",
             "I sell below that 900-litre floor in a quarter.")
    event = ("Final Q3 production was 600 litres from the first tank and 500 litres from the second. "
             f"The lab rejected 100 {unit}. Our share was 80%.")
    raw.update(observation_ids=["fact1", "fact2", "fact3"],
               plan=formula("add r1 r2", "subtract s1 r3", "multiply s2 r4"))
    raw["measurement"].update(
        condition_id="must1", metric="Accepted production", threshold="900 litres", kind="level",
        cadence="quarter", operator=">=", calculation="direct",
        readings=[dict(fact_id=f"fact{i}", metric=m, quantity=q, period="Q3", status="actual")
                  for i, m, q in [(1, "first tank", "600 litres"), (1, "second", "500 litres"),
                                  (2, "lab rejected", f"100 {unit}"), (3, "share", "80%")]])
    checks = []
    result = ai_monitor._parse_classification_response(
        json.dumps(raw), conditions=terms, event=event, repairable=checks)
    assert result.severity == "warning" and bool(checks) is eligible
    if eligible:
        receipt = checks[0].confirm(json.dumps({"plan": raw["plan"]}))
        assert receipt["results"] == ["800"]


@pytest.mark.parametrize("period,eligible", [("the cohort", True), ("summer cohort", False)])
def test_fixed_credit_must_share_the_contract_period(period, eligible):
    raw, _ = comparison()
    terms = ("Pricing matters.",
             "For the spring cohort, fees less refunds must average at least $80 per booking.",
             "I sell if that net average is below $80 for the spring cohort.")
    event = ("The spring cohort closed. East had 100 bookings at $90 and West had 50 bookings at $60. "
             f"Refunds totalled $300 across {period}.")
    raw.update(observation_ids=["fact1", "fact2", "fact3"],
               plan=formula("multiply r1 r2", "multiply r3 r4", "add s1 s2", "subtract s3 r5",
                            "add r1 r3", "divide s4 s5"))
    raw["measurement"].update(
        condition_id="must1", metric="fees less refunds", threshold="$80 per booking",
        operator="<", kind="level", readings=[
            dict(fact_id="fact2", metric=m, quantity=q, period="spring cohort", status="actual")
            for m, q in [("East", "100"), ("at", "$90"), ("West", "50"), ("at", "$60")]
        ] + [dict(fact_id="fact3", metric="Refunds", quantity="$300", period=period, status="actual")])
    checks = []
    ai_monitor._parse_classification_response(json.dumps(raw), conditions=terms, event=event, repairable=checks)
    assert bool(checks) is eligible
    if eligible:
        assert checks[0].confirm(json.dumps({"plan": raw["plan"]}))["results"] == ["78"]

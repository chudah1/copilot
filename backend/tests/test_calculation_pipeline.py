"""Exercise the full classification seam, including the independent model call."""
import json
from unittest.mock import AsyncMock

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services import ai_monitor
from tests.test_plan_reconstruction import formula


def margin():
    terms = ("A stable fee business.",
             "I measure the annual operating margin as fees less overhead and refunds divided by fees.",
             "I sell if the annual operating margin falls below 30%.")
    event = "Annual fees were $500 in 2026. Overhead was $310 in 2026. Refunds were $75 in 2026."
    readings = [dict(fact_id=f"fact{i}", quantity=q, metric=m, period="2026", status="actual")
                for i, q, m in [(3, "$75", "Refunds"), (1, "$500", "fees"), (2, "$310", "Overhead")]]
    raw = dict(basis="breach", direction="threatens", stage="completed", scope="direct", trigger="decisive",
               condition_ids=["must1", "break1"], observation_ids=["fact1", "fact2", "fact3"],
               analysis="Margin was 99%.", plan=formula("add r1 r3", "subtract r2 s1", "percentage s2 r2"),
               measurement=dict(condition_id="break1", metric="annual operating margin", threshold="30%",
                                operator="<", kind="level", cadence="year", count=1,
                                calculation="ratio", readings=readings))
    return raw, dict(conditions=terms, event=event)


@pytest.mark.asyncio
async def test_unfamiliar_formula_uses_source_identity_and_both_plans(monkeypatch):
    raw, ctx = margin()
    witness = formula("subtract r1 r2", "subtract s1 r3", "percentage s2 r1")
    call = AsyncMock(return_value=json.dumps({"plan": witness}))
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    call.assert_awaited_once()
    assert call.await_args.kwargs == {"reconstruct": True}
    assert all(x not in call.await_args.args[2] for x in ("500", "310", "75", "99%", "threatens", "s1"))
    assert result.severity == "thesis_breaking" and "23%" in result.analysis
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert receipt.results == ["23"] and receipt.unit == "%"
    assert [r.quantity for r in receipt.inputs] == ["$75", "$500", "$310"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["confirmed", "warning", "pressure", "stale", "safe", "abstain",
                                  "disagree", "unavailable", "forecast", "peer", "unrelated", "no_exit"])
async def test_a_missing_plan_is_not_a_verdict_about_a_written_formula(monkeypatch, mode):
    raw, ctx = margin()
    proposal = {k: raw[k] for k in ("measurement", "plan", "observation_ids", "condition_ids")}
    raw.update(basis="context", direction="supports", condition_ids=[], observation_ids=[],
               measurement=None, plan=None, analysis="The margin stayed above the limit at 99%.")
    witness = formula("subtract r1 r2", "subtract s1 r3", "percentage s2 r1")
    if mode in {"warning", "pressure"}:
        raw.update(basis="pressure", direction="threatens")
        if mode == "warning":
            witness = None
    elif mode == "stale":
        proposal["measurement"]["readings"][0]["period"] = "2025"
    elif mode == "safe":
        ctx["event"] = ctx["event"].replace("$310", "$210")
        proposal["measurement"]["readings"][2]["quantity"] = "$210"
    elif mode == "abstain":
        proposal = dict(measurement=None, plan=None, observation_ids=[], condition_ids=[])
    elif mode == "disagree":
        witness = formula("add r1 r2", "subtract s1 r3", "percentage s2 r1")
    elif mode == "forecast":
        ctx["event"] = ctx["event"].replace("Annual fees were", "Annual fees are forecast at")
    elif mode == "peer":
        raw["scope"] = "peer_results"
    elif mode == "unrelated":
        ctx["event"] = "Two factories opened, with 450 jobs across 3 buildings."
    elif mode == "no_exit":
        ctx["conditions"] = (*ctx["conditions"][:2], "I'll check again later.")
    call = AsyncMock(side_effect=[TimeoutError() if mode == "unavailable" else json.dumps(proposal),
                                  json.dumps({"plan": witness})])
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    if mode in {"forecast", "peer", "unrelated", "no_exit"}:
        call.assert_not_called()
    else:
        assert call.await_count == (2 if mode in {"confirmed", "disagree", "warning", "pressure"} else 1)
        prompt = call.await_args_list[0].args[2]
        assert "99%" not in prompt and "supports" not in prompt and "fact1" in prompt
        if call.await_count == 2:
            assert call.await_args.kwargs == {"reconstruct": True}
            assert "500" not in call.await_args.args[2]
        assert "99%" not in result.analysis
    if mode in {"confirmed", "pressure"}:
        assert result.severity == "thesis_breaking" and result.calculation["results"] == ["23"]
    else:
        assert result.severity == ("warning" if mode == "warning" else "info") and result.calculation is None


@pytest.mark.asyncio
@pytest.mark.parametrize("analysis,keep", [
    ("Annual fees grew to $500. More customers paid on time.", True),
    ("Annual fees were $500, above the limit.", False),
    ("The margin reached 98%.", False),
])
async def test_unverified_comparisons_do_not_erase_independent_facts(monkeypatch, analysis, keep):
    raw, ctx = margin()
    raw.update(basis="context", direction="supports", condition_ids=[], observation_ids=[],
               measurement=None, plan=None, analysis=analysis)
    monkeypatch.setattr(ai_monitor, "_assessment", AsyncMock(side_effect=TimeoutError()))
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity == "info" and result.direction == ("supports" if keep else "neutral")
    assert result.analysis == (analysis if keep else ctx["event"])


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["period", "currency", "exit", "forecast", "omitted", "uncited", "threshold"])
async def test_invalid_compositions_do_not_reach_the_witness(problem, monkeypatch):
    raw, ctx = margin()
    r = raw["measurement"]["readings"][0]
    if problem == "period":
        ctx["event"] = ctx["event"].replace("$75 in 2026", "$75 in 2025")
        r["period"] = "2025"
    elif problem == "currency":
        ctx["event"] = ctx["event"].replace("$75", "£75")
        r["quantity"] = "£75"
    elif problem == "exit":
        ctx["conditions"] = (*ctx["conditions"][:2], ctx["conditions"][2].replace("sell", "review"))
    elif problem == "forecast":
        ctx["event"] = ctx["event"].replace("Refunds were", "Refunds are projected to reach")
    elif problem == "omitted":
        ctx["event"] += " An additional $120 of fees was booked in 2026."
    elif problem == "uncited":
        raw["observation_ids"].remove("fact3")
    elif problem == "threshold":
        raw["measurement"]["threshold"] = "35%"
    call = AsyncMock()
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    call.assert_not_awaited()
    assert result.severity == "warning" and not result.calculation


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["shared", "wrong_label", "different_role", "repeated_deduction"])
async def test_reuse_is_by_citation_not_numeric_value(monkeypatch, mode):
    raw, ctx = margin()
    inputs = raw["measurement"]["readings"]
    inputs.append(dict(inputs[1]))
    raw["plan"]["steps"][-1]["inputs"][1] = "r4"
    witness = formula("add r2 r3", "subtract r1 s1", "percentage s2 r1")
    if mode == "wrong_label":
        inputs[-1]["metric"] = "annual"
    if mode == "repeated_deduction":
        inputs[-1] = dict(inputs[0])
        raw["plan"] = formula("add r1 r3 r4", "subtract r2 s1", "percentage s2 r2")
    if mode == "different_role":
        # Identical values and result, but the two plans disagree about the base.
        ctx["event"] = ctx["event"].replace("$310", "$500")
        inputs[2]["quantity"] = "$500"
        witness["steps"][-1]["inputs"][1] = "r2"
    call = AsyncMock(return_value=json.dumps({"plan": witness}))
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert call.await_count == int(mode in {"shared", "different_role"})
    if mode == "shared":
        assert result.severity == "thesis_breaking" and len(result.calculation["inputs"]) == 3
    else:
        assert result.severity == "warning" and not result.calculation and "99%" not in result.analysis


@pytest.mark.parametrize("quarters,count,eligible", [
    (("Q1", "Q2"), 2, True), (("Q1", "Q2"), 1, True), (("Q2", "Q3"), 2, False),
    (("Q1", "Q2"), 3, False), (("Q1", "Q1"), 2, False),
])
def test_aggregate_counts_input_periods_or_one_result_but_never_invents_a_quarter(quarters, count, eligible):
    raw, ctx = margin()
    ctx["conditions"] = ("Scale matters.", "Use total sales less returns divided by total sales.",
                         "I sell if the first-half margin falls below 80%.")
    ctx["event"] = f"{quarters[0]} sales were $50 and returns were $12. {quarters[1]} sales were $90 and returns were $23."
    raw.update(plan=formula("add r1 r3", "add r2 r4", "subtract s1 s2", "percentage s3 s1"),
               observation_ids=["fact1", "fact2"])
    raw["measurement"].update(
        metric="first-half margin", cadence="other", count=count, threshold="80%",
        readings=[dict(fact_id=f"fact{i}", metric=label, quantity=q, period=quarters[i-1], status="actual")
                  for i, label, q in [(1, "sales", "$50"), (1, "returns", "$12"),
                                      (2, "sales", "$90"), (2, "returns", "$23")]])
    pending = []
    ai_monitor._parse_classification_response(json.dumps(raw), repairable=pending, **ctx)
    assert bool(pending) == eligible
    if eligible:
        assert pending[0].confirm(json.dumps({"plan": raw["plan"]}))["results"] == ["75"]

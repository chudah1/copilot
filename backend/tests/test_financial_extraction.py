"""End-to-end checks at the point where a calculation can change an alert."""
import json
from unittest.mock import AsyncMock

import pytest

from app.schemas.calculation import CalculationReceipt
from app.services import ai_monitor
from tests.test_calculation_pipeline import margin
from tests.test_plan_reconstruction import formula


def reading(i, metric, quantity, period=""):
    return dict(fact_id=f"fact{i}", metric=metric, quantity=quantity, period=period, status="actual")


async def assess(monkeypatch, raw, context, plan):
    call = AsyncMock(return_value=json.dumps({"plan": plan}))
    monkeypatch.setattr(ai_monitor, "_assessment", call)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), context)
    return result, call


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [None, "wrong_column", "wrong_period", "header", "unreported",
                                     "threshold", "wrong_rule", "competing_exit", "other_definition",
                                     "other_definition_exit", "missing_plan"])
async def test_shared_heading_and_distinct_exit_citation(monkeypatch, problem):
    raw, ctx = margin()
    ctx["conditions"] = ("Low waste matters.", "I measure spoilage as losses divided by shipments.",
                         "Above 12% on that basis, I'm out.")
    header = "Figures in thousands of euros, in this order: shipments, losses."
    ctx["event"] = f"{header} Q2 2025: 500, 80."
    raw.update(observation_ids=["fact1", "fact2"], plan=formula("percentage r1 r2"))
    test = raw["measurement"]
    test.update(condition_id="must1", metric="spoilage", threshold="12%", cadence="quarter", operator=">",
                readings=[reading(2, "losses", "80", "Q2 2025"), reading(2, "shipments", "500", "Q2 2025")])
    if problem == "wrong_column":
        ctx["event"] = ctx["event"].replace("shipments, losses", "losses, shipments")
    elif problem == "wrong_period":
        test["readings"][0]["period"] = "Q1 2025"
    elif problem == "header":
        raw["observation_ids"].remove("fact1")
    elif problem == "unreported":
        ctx["event"] = ctx["event"].replace("Figures", "Forecast figures")
    elif problem == "threshold":
        test["threshold"] = "10%"
    elif problem == "wrong_rule":
        ctx["conditions"] = (*ctx["conditions"][:2], "I sell if payroll is above 12%.")
    elif problem == "competing_exit":
        ctx["conditions"] = (*ctx["conditions"][:2], ctx["conditions"][2] + " I also sell below 4%.")
    elif problem in {"other_definition", "other_definition_exit"}:
        ctx["conditions"] = ("", ctx["conditions"][1] + " I measure returns as refunds divided by orders.",
                             "I sell if returns exceed 12% on that basis.")
        raw["condition_ids"].append("must2")
        if problem == "other_definition_exit":
            test["condition_id"] = "break1"
    elif problem == "missing_plan":
        raw["plan"] = None
    result, call = await assess(monkeypatch, raw, ctx, formula("percentage r2 r1"))
    if problem:
        call.assert_not_awaited()
        assert result.severity == "warning" and result.calculation is None
        return
    call.assert_awaited_once()
    assert result.severity == "thesis_breaking"
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert receipt.results == ["16"] and receipt.condition == ctx["conditions"][2]
    assert all(r.quote == ctx["event"] for r in receipt.inputs)
    prompt = call.await_args.args[2]
    assert "[r1:€]" in prompt and "500" not in prompt and "80" not in prompt
    assert json.loads(prompt)["cells"] == {"r1": {"row": "Q2 2025", "column": "shipments"},
                                           "r2": {"row": "Q2 2025", "column": "losses"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("denominator,eligible", [("£1 thousand", True), ("£1 million", False),
                                                  ("€1 thousand", False), ("thousand", False)])
async def test_fee_basis_is_visible_and_applied_once(monkeypatch, denominator, eligible):
    raw, ctx = margin()
    ctx["conditions"] = ("Fees matter.", f"I measure annual fees net of refunds per {denominator} of principal.",
                         "I sell if the annual net fee falls below £3 per thousand.")
    ctx["event"] = "Annual fees were £60. Refunds were £10. Principal was £20,000."
    raw.update(plan=formula("subtract r1 r2", "divide s1 r3"))
    raw["measurement"].update(metric="annual net fee", threshold="£3 per thousand",
                              readings=[reading(1, "fees", "£60"), reading(2, "Refunds", "£10"),
                                        reading(3, "Principal", "£20,000")])
    result, call = await assess(monkeypatch, raw, ctx, raw["plan"])
    if not eligible:
        call.assert_not_awaited()
        assert result.severity == "warning" and result.calculation is None
        return
    call.assert_awaited_once()
    receipt = CalculationReceipt.model_validate(result.calculation)
    assert receipt.results == ["2.5"] and receipt.unit == "£" and receipt.basis == 1000
    assert receipt.model_dump(mode="json") == result.calculation
    assert "£2.5 per £1,000" in result.analysis
    near_zero = receipt.model_copy(update={"results": ["0.000025"]})
    from app.services.verification import _verified_result_text
    assert "£0.000025 per £1,000" in _verified_result_text(near_zero.model_dump())


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [None, "wrong_sign", "stale", "disconnected", "multiple"])
async def test_trailing_results_require_matching_flows_and_one_sink(monkeypatch, problem):
    raw, ctx = margin()
    ctx["conditions"] = ("Scale matters.", "My margin is receipts less freight divided by receipts over the latest twelve months.",
                         "I sell if my margin is below 40%.")
    header = "Figures in millions of pounds, in this order: receipts, freight."
    rows = [("Fiscal year 2024", "300", "180"), ("H1 2024", "130", "60"), ("H1 2025", "150", "90")]
    if problem == "stale":
        rows[-1] = ("H1 2026", "150", "90")
    ctx["event"] = " ".join([header] + [f"{period}: {x}, {y}." for period, x, y in rows])
    raw["observation_ids"] = ["fact1", "fact2", "fact3", "fact4"]
    raw["plan"] = formula("subtract r1 r3", "add s1 r5", "subtract r2 r4", "add s3 r6",
                          "subtract s2 s4", "percentage s5 s2")
    raw["plan"]["outputs"] = [f"s{i+1}" for i in range(6)]
    raw["measurement"].update(
        metric="margin", threshold="40%", cadence="other",
        readings=[reading(i, label, q, p) for i, (p, x, y) in enumerate(rows, 2)
                  for label, q in [("receipts", x), ("freight", y)]])
    if problem == "wrong_sign":
        raw["plan"]["steps"][0]["operation"] = "add"
    elif problem == "disconnected":
        raw["plan"]["steps"][-1]["inputs"][0] = "s4"
    elif problem == "multiple":
        raw["measurement"]["count"] = 2
    witness = formula("add r1 r5", "subtract s1 r3", "add r2 r6", "subtract s3 r4",
                      "subtract s2 s4", "percentage s5 s2")
    result, call = await assess(monkeypatch, raw, ctx, witness)
    if problem:
        call.assert_not_awaited()
        assert result.severity == "warning" and not result.calculation
    else:
        call.assert_awaited_once()
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.results == ["34.375"] and receipt.plan.outputs == ["s6"]


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [None, "forecast_total", "not_included", "wrong_base",
                                     "not_excluded", "unsupported_amount", "overstated", "different_credit",
                                     "uncited", "unrelated", "other_metric", "already_deducted", "cost", "twice"])
async def test_only_a_disclosed_credit_can_be_removed_from_its_actual_total(monkeypatch, problem):
    raw, ctx = margin()
    ctx["conditions"] = ("Cash matters.", "My coverage is earnings excluding projected rebates divided by rent.",
                         "I sell if annual coverage falls below two times.")
    ctx["event"] = "Annual earnings of £95 included £15 of projected rebates. Rent was £45."
    raw.update(observation_ids=["fact1", "fact2"], plan=formula("subtract r1 r2", "divide s1 r3"))
    r = reading(1, "projected rebates", "£15")
    r["status"] = "other"
    raw["measurement"].update(metric="annual coverage", threshold="two times",
                              readings=[reading(1, "earnings", "£95"), r, reading(2, "rent", "£45")])
    if problem == "forecast_total":
        ctx["event"] = ctx["event"].replace("Annual", "Projected annual")
    elif problem == "not_included":
        ctx["event"] = ctx["event"].replace("included", "excluded")
    elif problem == "wrong_base":
        raw["plan"] = formula("subtract r3 r2", "divide s1 r1")
    elif problem == "not_excluded":
        ctx["conditions"] = ("", "My coverage is earnings divided by rent.", ctx["conditions"][2])
    elif problem == "unsupported_amount":
        r["quantity"] = "£16"
    elif problem == "overstated":
        ctx["event"] = ctx["event"].replace("£15", "£105")
        r["quantity"] = "£105"
    elif problem == "different_credit":
        ctx["conditions"] = ("", "My coverage is earnings excluding projected sales divided by rent.", ctx["conditions"][2])
    elif problem == "uncited":
        raw["condition_ids"] = ["break1"]
    elif problem == "unrelated":
        ctx["conditions"] = ("", "My coverage is earnings divided by rent. I measure revenue excluding projected rebates.",
                             ctx["conditions"][2])
    elif problem == "other_metric":
        ctx["conditions"] = ("", "My coverage is earnings divided by rent excluding projected rebates.",
                             ctx["conditions"][2])
    elif problem == "already_deducted":
        ctx["event"] = ctx["event"].replace("rebates.", "rebates that were already deducted.")
    elif problem == "cost":
        ctx["conditions"] = tuple(s.replace("rebates", "costs") for s in ctx["conditions"])
        ctx["event"] = ctx["event"].replace("rebates", "costs")
        r["metric"] = "projected costs"
    elif problem == "twice":
        ctx["conditions"] = ("", ctx["conditions"][1] + " A miss only counts if it happens twice.",
                             ctx["conditions"][2])
    result, call = await assess(monkeypatch, raw, ctx, raw["plan"])
    if problem:
        call.assert_not_awaited()
        assert result.severity == "warning" and not result.calculation
    else:
        call.assert_awaited_once()
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.results[0].startswith("1.777") and "projected rebates" in receipt.inputs[1].quote


@pytest.mark.asyncio
@pytest.mark.parametrize("date,valid", [("fiscal year-end", True), ("quarter-end", False)])
async def test_trailing_metric_at_the_same_year_end_requires_a_complete_year(monkeypatch, date, valid):
    raw, ctx = margin()
    ctx["conditions"] = ("", f"At {date} I use trailing earnings after excluding projected credits divided by sales.",
                         "I sell if the annual margin falls below 40%.")
    ctx["event"] = "Full-year earnings of $55 included $15 of projected credits. Annual sales were $110."
    raw.update(observation_ids=["fact1", "fact2"], plan=formula("subtract r1 r2", "percentage s1 r3"))
    raw["measurement"].update(metric="annual margin", threshold="40%",
                              readings=[reading(1, "earnings", "$55"), reading(1, "projected credits", "$15"),
                                        reading(2, "sales", "$110")])
    result, call = await assess(monkeypatch, raw, ctx, raw["plan"])
    assert call.await_count == int(valid)
    assert result.severity == ("thesis_breaking" if valid else "warning")


@pytest.mark.asyncio
@pytest.mark.parametrize("movement", ["opened with", "closed with", "forecast"])
async def test_split_period_and_movement_must_both_match_the_value(monkeypatch, movement):
    raw, ctx = margin()
    ctx["conditions"] = ("", "I divide quarterly sales by the average of opening and closing members.",
                         "I sell on a year-over-year drop of more than 10% in quarterly sales per member.")
    ctx["event"] = ("Q2 sales were £120 against £200 a year earlier. "
                    "Members rose from 12 at the start of the quarter to 18 at the close. "
                    "In last year's second quarter we opened with 18 members and closed with 22.")
    prior = "last year's second quarter"
    raw["measurement"].update(metric="quarterly sales per member", threshold="10%", operator=">",
                              kind="decrease", cadence="quarter", readings=[
        reading(1, "sales", "£120", "Q2"), reading(2, "Members", "12", "at the start of the quarter"),
        reading(2, "Members", "18", "at the close"), reading(1, "sales", "£200", "a year earlier"),
        reading(3, "members", "18", f"{prior} {movement}"), reading(3, "members", "22", f"{prior} closed with")])
    raw["plan"] = formula("average r2 r3", "divide r1 s1", "average r5 r6", "divide r4 s3",
                          "subtract s4 s2", "percentage s5 s4")
    witness = formula("average r3 r4", "divide r1 s1", "average r5 r6", "divide r2 s3", "change s2 s4")
    result, call = await assess(monkeypatch, raw, ctx, witness)
    if movement != "opened with":
        call.assert_not_awaited()
        assert result.severity == "warning" and not result.calculation
    else:
        call.assert_awaited_once()
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.results == ["20"] and receipt.inputs[-1].period == prior


@pytest.mark.asyncio
async def test_unrelated_numbers_do_not_block_a_completed_event(monkeypatch):
    raw, ctx = margin()
    ctx["conditions"] = ("", "I measure fees per £1 thousand of principal.", "I sell if the company defaults on its debt.")
    ctx["event"] = "The company defaulted on its debt. Figures in millions of pounds, in this order: fees, principal. Q2: 2, 50."
    raw.update(observation_ids=["fact1"], condition_ids=["break1"], plan=None, measurement=None,
               analysis="The company defaulted on its debt.")
    result, call = await assess(monkeypatch, raw, ctx, None)
    call.assert_not_awaited()
    assert result.severity == "thesis_breaking"


@pytest.mark.asyncio
async def test_legacy_response_cannot_omit_a_price_basis(monkeypatch):
    _, ctx = margin()
    ctx["conditions"] = ("", "I measure fees per £1 thousand of principal.", "I sell below £3 per thousand.")
    ctx["event"] = "Annual fees were £500. Principal was £20,000."
    raw = dict(severity="thesis_breaking", scope="direct", stage="completed", direction="threatens",
               condition=ctx["conditions"][2], observation=ctx["event"], analysis="The fee was £0.40.")
    result, call = await assess(monkeypatch, raw, ctx, None)
    call.assert_not_awaited()
    assert result.severity == "warning" and "£0.40" not in result.analysis


@pytest.mark.asyncio
@pytest.mark.parametrize("citation,expected", [("why1", "warning"), ("break2", "thesis_breaking")])
async def test_a_business_concern_does_not_override_a_written_limit(monkeypatch, citation, expected):
    raw, ctx = margin()
    ctx["conditions"] = ("I like that customers rarely need support.", "I track tickets per member.",
                         "I'll sell if that figure rises by more than 10%. I also sell if the licence is revoked.")
    ctx["event"] = "Support calls rose. The regulator revoked the licence."
    raw.update(condition_ids=[citation], observation_ids=["fact1" if citation == "why1" else "fact2"],
               plan=None, measurement=None, analysis="The business has changed.")
    confirm = AsyncMock(return_value=json.dumps(dict(
        met=True, condition_id="break2", fact_ids=["fact2"], exit_quote="I also sell if the licence is revoked.")))
    monkeypatch.setattr(ai_monitor, "_assessment", confirm)
    result = await ai_monitor._verify_assessment(None, "openai", json.dumps(raw), ctx)
    assert result.severity == expected

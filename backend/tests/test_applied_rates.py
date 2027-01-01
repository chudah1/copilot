"""A reported rate can repair an ill-typed proposal, never the independent check."""
import json
from fractions import Fraction

import pytest

from app.services import ai_monitor
from app.services.calculation_engine import Amount, Plan
from app.services.plan_identity import normalize_applied_rates
from tests.test_plan_reconstruction import comparison, formula


def _proposal():
    raw, _ = comparison()
    ctx = dict(conditions=(
        "Capacity matters.",
        "Bottled production must be at least 650 litres each quarter. "
        "I count the extract left after lab rejections plus supplier deliveries.",
        "I sell below that 650-litre floor in a quarter.",
    ), event=("The Q3 factory processed 1,000 litres. Extraction yield was 80%. "
              "The lab rejected 25% of the extract. A supplier delivered 40 litres."))
    raw.update(condition_ids=["must1", "must2", "break1"], observation_ids=["fact1", "fact2", "fact3", "fact4"],
               plan=formula("percentage r1 r2", "percentage s1 r3", "subtract s1 s2", "add s3 r4"))
    raw["measurement"].update(
        condition_id="must1", metric="Bottled production", threshold="650 litres", kind="level",
        cadence="quarter", operator=">=", calculation="ratio",
        readings=[dict(fact_id=f"fact{i}", metric=m, quantity=q, period="Q3", status="actual")
                  for i, (m, q) in enumerate([("factory processed", "1,000 litres"), ("Extraction yield", "80%"),
                                              ("lab rejected", "25%"), ("supplier delivered", "40 litres")], 1)])
    return raw, ctx


def test_applied_rates_need_independent_multiplication_and_exact_operands():
    raw, ctx = _proposal()
    checks = []
    result = ai_monitor._parse_classification_response(json.dumps(raw), repairable=checks, **ctx)
    assert result.severity == "warning" and result.calculation is None
    check, = checks
    assert "multiply" not in check.prompt and "percentage" not in check.prompt
    valid = formula("multiply r1 r2", "multiply s1 r3", "subtract s1 s2", "add s3 r4")
    receipt = check.confirm(json.dumps({"plan": valid}))
    assert receipt["plan"] == valid and receipt["results"] == ["640"]
    for invalid in (raw["plan"], None, formula("multiply r1 r3", "multiply s1 r2", "subtract s1 s2", "add s3 r4")):
        with pytest.raises(ValueError):
            check.confirm(json.dumps({"plan": invalid}))


@pytest.mark.parametrize("invalid", ["unit", "fraction", "wrong_order", "above_limit"])
def test_applied_rate_recovery_cannot_supply_missing_proof(invalid):
    raw, ctx = _proposal()
    rows = raw["measurement"]["readings"]
    if invalid == "unit":
        ctx["event"] = ctx["event"].replace("40 litres", "40 gallons")
        rows[-1]["quantity"] = "40 gallons"
    elif invalid == "fraction":
        ctx["event"] = ctx["event"].replace("80%", "0.80")
        rows[1]["quantity"] = "0.80"
    elif invalid == "wrong_order":
        raw["plan"]["steps"][0]["inputs"].reverse()
    else:
        ctx["event"] = ctx["event"].replace("40 litres", "60 litres")
        rows[-1]["quantity"] = "60 litres"
    checks = []
    result = ai_monitor._parse_classification_response(json.dumps(raw), repairable=checks, **ctx)
    assert result.severity == "warning" and result.calculation is None and not checks


def test_valid_ratios_and_derived_percentages_are_never_reinterpreted():
    raw = Plan.model_validate(formula("percentage r1 r2", "percentage r3 r4", "percentage s1 s2"))
    amounts = [Amount(Fraction(i), unit, None) for i, unit in enumerate(("%", "%", "£", "£"), 1)]
    assert normalize_applied_rates(raw, amounts) is raw
    derived = Plan.model_validate(formula("percentage r1 r2", "percentage r3 s1"))
    assert normalize_applied_rates(derived, amounts[:3]) is derived

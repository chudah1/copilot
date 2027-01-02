from fractions import Fraction

import pytest

from app.services.alert_measurements import Reading
from app.services.currencies import CURRENCIES, currency_prefix
from app.services.figure_catalog import figures, masked
from app.services.plan_operands import locate_operand


def test_taiwan_dollar_alias_matches_iso_but_not_bare_dollars():
    facts = {"fact1": "Revenue was NT$4.25 billion, up from TWD 3 billion. Fees were $50."}
    catalog = figures(facts, "f")
    assert [(f.unit, f.value) for f in catalog.values()] == [
        ("TWD", 4_250_000_000), ("TWD", 3_000_000_000), ("$", 50)]
    assert masked(facts, catalog)["fact1"] == (
        "Revenue was [f1:TWD], up from [f2:TWD]. Fees were [f3:$].")
    assert "TWD" in CURRENCIES and currency_prefix("TWD") == "TWD "


@pytest.mark.parametrize("quote,value,unit", [
    ("HK$1.125 trillion", 1_125_000_000_000, "HKD"),
    ("₩0.4 trillion", 400_000_000_000, "₩"),
    ("TWD half a trillion", 500_000_000_000, "TWD"),
    ("NT$3,000", 3_000, "TWD"),
    ("1 bp", Fraction(1, 100), "points"),
    ("37.5bp", Fraction(3, 8), "points"),
    ("60 BPS", Fraction(3, 5), "points"),
])
def test_source_limit_and_operand_share_the_entire_quote(quote, value, unit):
    fact = f"Costs reached {quote}."
    limit = figures({"break1": f"I exit above {quote}."}, "c")["c1"]
    reading = Reading(fact_id="fact1", metric="Costs", quantity=quote, period="", status="actual")
    operand = locate_operand(reading, fact)
    assert (limit.quote, limit.value, limit.unit) == (quote, value, unit)
    assert (fact[operand.start:operand.end], operand.value, operand.unit) == (quote, value, unit)


@pytest.mark.parametrize("quote", [
    "NT$4 bp", "USD NT$12", "NT$-1", "1 trillion", "£4 trillion million", "4% bp", "1 bp bp",
])
def test_incomplete_or_conflicting_denominations_fail_closed(quote):
    with pytest.raises(ValueError):
        figures({"fact1": f"Costs were {quote}."}, "f")

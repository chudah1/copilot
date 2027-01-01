"""Ratios with different source labels still need independently bound economic roles."""
from decimal import Decimal

import pytest

from app.services.calculation_engine import Plan, Step
from app.services.calculation_grounding import verify_plan


def check(stop, must, facts, rows, threshold, operator, *, cadence="year", reverse=False, target=False):
    cited = {"break1": stop, "must1": must}
    source = {f"fact{i}": text for i, text in enumerate(facts, 1)}
    measurement = dict(
        condition_id="must1" if target else "break1", metric=must, threshold=threshold,
        operator=operator, kind="level", cadence=cadence, count=1, calculation="ratio",
        readings=[dict(fact_id=f"fact{i}", quantity=q, metric=name, period=period, status="actual")
                  for i, q, name, period in rows])
    steps = [Step(operation="subtract", inputs=["r1", "r2"])] if len(rows) == 3 else []
    refs = ["s1", "r3"] if steps else ["r1", "r2"]
    steps.append(Step(operation="percentage", inputs=refs[::-1] if reverse else refs))
    plan = Plan(steps=steps, outputs=[f"s{len(steps)}"])
    try:
        return verify_plan(plan, measurement, conditions=cited, facts=source)
    except ValueError:
        return None


@pytest.mark.parametrize("suffix,ok", [
    ("of those still active at year end", True),
    ("new accounts at year end", False),
    ("of those still active at the previous year end", False),
])
def test_survivors_must_belong_to_opening_cohort(suffix, ok):
    result = check("I exit if annual account retention in Europe falls below 90%.",
                   "Europe must retain at least 90% of its opening accounts.",
                   [f"Europe reported 400 accounts at the start of the year, 340 {suffix}."],
                   [(1, "340", "accounts", "year end"), (1, "400", "accounts", "start of the year")],
                   "90%", "<")
    assert bool(result) == ok
    if result:
        assert result["results"] == ["85"]


@pytest.mark.parametrize("segment,ok", [("Europe", True), ("Pacific", False)])
def test_renewals_are_for_the_named_segment(segment, ok):
    result = check("I exit if annual account retention in Europe falls below 90%.",
                   "Europe must retain at least 90% of its opening accounts.",
                   [f"{segment} started the year with 400 accounts, of which 340 renewed by year end."],
                   [(1, "340", "accounts", "year end"), (1, "400", "accounts", "started the year")],
                   "90%", "<")
    assert bool(result) == ok


@pytest.mark.parametrize("base,amount,reverse,ok", [
    ("averaged", "$200 million", False, True),
    ("averaged", "$300 million", False, False),
    ("averaged", "$200 million", True, False),
    ("closed at", "$200 million", False, False),
    ("averaged", "£200 million", False, False),
])
def test_net_loss_share_cannot_use_the_closing_balance(base, amount, reverse, ok):
    result = check("I exit after one fiscal year above 4% on that measure.",
                   "I track net losses as a share of average advances.",
                   ["The fiscal year closed with $15 million in losses and $3 million in recoveries.",
                    f"Advances {base} {amount} over the year."],
                   [(1, "$15 million", "losses", "fiscal year"), (1, "$3 million", "recoveries", "fiscal year"),
                    (2, amount, "Advances", "over the year")], "4%", ">", reverse=reverse)
    assert bool(result) == ok
    if result:
        assert result["results"] == ["6"]


@pytest.mark.parametrize("book,offset,ok", [
    ("Real estate", "recoveries", True),
    ("Retail", "recoveries", False),
    ("Real estate", "recoveries on car loans", False),
])
def test_average_balance_must_be_for_the_named_book(book, offset, ok):
    result = check("I exit after one fiscal year above 4% on that measure.",
                   "I compare real estate net losses as a share of average real estate advances.",
                   [f"The fiscal year closed with $15 million in real estate losses and $3 million in {offset}.",
                    f"{book} advances averaged $200 million over the year."],
                   [(1, "$15 million", "losses", "fiscal year"), (1, "$3 million", "recoveries", "fiscal year"),
                    (2, "$200 million", "advances", "over the year")], "4%", ">")
    assert bool(result) == ok


@pytest.mark.parametrize("start,ok", [("July 1", True), ("September 1", False)])
def test_net_flows_use_the_correct_opening_date(start, ok):
    result = check("One quarter above 5% on that net basis ends my case.",
                   "Quarterly net returns, meaning units returned less units exchanged, must stay at or below 5% of opening inventory.",
                   [f"The quarter ended September 30, 2026 with inventory of 500 units on {start}.",
                    "Buyers returned 50 units during the quarter and exchanged 20 units before September 30."],
                   [(2, "50 units", "returned", "during the quarter"),
                    (2, "20 units", "exchanged", "before September 30"),
                    (1, "500 units", "inventory", start)], "5%", "<=", cadence="quarter", target=True)
    assert bool(result) == ok
    if result:
        assert result["results"] == ["6"]


@pytest.mark.parametrize("included,ok", [("including", True), ("of which", True), ("excluding", False),
                                         ("including a forecast of", False)])
def test_optional_units_are_not_binding_commitments(included, ok):
    result = check("I exit if binding commitments cover less than 70% of planned output.",
                   "Optional volume does not count.",
                   [f"Of 500 seats planned for next year, clients signed for 425 seats {included} 125 seats they can cancel without penalty."],
                   [(1, "425 seats", "signed for", "next year"),
                    (1, "125 seats", "cancel without penalty", "next year"),
                    (1, "500 seats", "seats planned", "next year")], "70%", "<")
    assert bool(result) == ok
    if result:
        assert Decimal(result["results"][0]) == 60

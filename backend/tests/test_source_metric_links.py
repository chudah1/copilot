"""A formula quote, named result and abbreviated source cell can each differ."""
import pytest

from app.schemas.calculation import CalculationReceipt
from tests.test_calculation_pipeline import margin
from tests.test_financial_extraction import assess, reading
from tests.test_plan_reconstruction import formula


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [None, "different_subject", "different_population", "wrong_input",
                                     "unrelated_formula", "uncited_pool", "second_definition", "foreign_scope",
                                     "conditional_tail", "disagree"])
async def test_pooled_rate_names_the_observed_numerator(monkeypatch, problem):
    raw, ctx = margin()
    ctx["conditions"] = ("", "I pool the two latest delivery cohorts in the monthly update. "
                         "I divide the number of packages delivered within 30 days by all eligible packages.",
                         "I sell on the first published update where that pooled delivery rate is below 80%.")
    ctx["event"] = ("The update covers two cohorts. The older one had 60 packages at day 30. "
                    "It had 42 deliveries. The newer cohort had 80 packages. "
                    "There were 56 deliveries in the 30-day window. The groups do not overlap.")
    raw.update(condition_ids=["must1", "must2", "break1"], observation_ids=[f"fact{i}" for i in range(1, 7)],
               plan=formula("add r1 r3", "add r2 r4", "percentage s2 s1"))
    raw["measurement"].update(metric="number of packages delivered within 30 days by all eligible packages",
                              threshold="80%", cadence="other", readings=[
        reading(2, "packages", "60"), reading(3, "deliveries", "42"),
        reading(4, "packages", "80"), reading(5, "deliveries", "56")])
    _, definition, exit_text = ctx["conditions"]
    if problem == "different_subject":
        exit_text = exit_text.replace("delivery rate", "collection rate")
    elif problem == "different_population":
        exit_text = exit_text.replace("pooled", "pooled wholesale")
    elif problem == "wrong_input":
        raw["measurement"]["readings"][-1]["metric"] = "collections"
        ctx["event"] = ctx["event"].replace("56 deliveries", "56 collections")
    elif problem == "unrelated_formula":
        raw["measurement"]["metric"] = "eligible packages"
    elif problem == "uncited_pool":
        raw["condition_ids"].remove("must1")
    elif problem == "second_definition":
        definition += " I divide the number of deliveries by all collections."
    elif problem == "foreign_scope":
        exit_text = exit_text.replace("published update", "published wholesale update")
    elif problem == "conditional_tail":
        exit_text = exit_text.replace("80%.", "80% in Europe.")
    ctx["conditions"] = ("", definition, exit_text)
    witness = None if problem == "disagree" else raw["plan"]
    result, call = await assess(monkeypatch, raw, ctx, witness)
    assert call.await_count == int(problem in {None, "disagree"})
    if problem:
        assert result.severity == "warning" and not result.calculation
    else:
        assert CalculationReceipt.model_validate(result.calculation).results == ["70"]


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", [None, "different_alias", "different_basis", "different_parent",
                                     "different_period", "unknown_label", "expanded_tail", "competing_definition",
                                     "different_window", "modified_parent", "disagree"])
async def test_named_rate_and_local_abbreviation(monkeypatch, problem):
    raw, ctx = margin()
    metric = "account fees per £1 thousand of principal"
    ctx["conditions"] = ("", f"I pool the two most recent quarters. My yield is {metric}. "
                         "I exclude interest-free advances from principal.",
                         "I sell as soon as the two-quarter yield is under £4 per thousand.")
    ctx["event"] = ("The report covers consecutive quarters. The earlier quarter had £2,000 of principal, "
                    "including £500 of interest-free advances, and £5 of account fees. "
                    "The latest quarter had £3,000 of principal including £1,000 interest-free, and £7 of account fees.")
    raw.update(condition_ids=["must1", "must2", "must3", "break1"],
               plan=formula("subtract r1 r2", "subtract r4 r5", "add r3 r6", "add s1 s2", "divide s3 s4"))
    raw["measurement"].update(metric=metric, threshold="£4 per thousand", cadence="quarter", count=2, readings=[
        reading(i, name, value, period)
        for i, period, values in [(2, "earlier quarter", ["£2,000", "£500", "£5"]),
                                  (3, "latest quarter", ["£3,000", "£1,000", "£7"])]
        for name, value in zip(["principal", "interest-free advances", "account fees"], values, strict=True)])
    _, definition, exit_text = ctx["conditions"]
    if problem == "different_alias":
        exit_text = exit_text.replace("yield", "balance")
    elif problem == "different_basis":
        exit_text = exit_text.replace("two-quarter yield", "two-quarter overseas yield")
    elif problem == "different_parent":
        ctx["event"] = ctx["event"].replace("principal including", "sales including")
        raw["measurement"]["readings"][3]["metric"] = "sales"
    elif problem == "different_period":
        raw["measurement"]["readings"][4]["period"] = "earlier quarter"
    elif problem == "unknown_label":
        raw["measurement"]["readings"][4]["metric"] = "interest-free invoices"
    elif problem == "expanded_tail":
        ctx["event"] = ctx["event"].replace("interest-free,", "interest-free deposits,")
    elif problem == "competing_definition":
        definition += " My yield is account fees before refunds."
    elif problem == "different_window":
        exit_text = exit_text.replace("two-quarter", "three-quarter")
        raw["measurement"]["count"] = 3
    elif problem == "modified_parent":
        ctx["event"] = ctx["event"].replace("principal including", "unsecured principal including")
    ctx["conditions"] = ("", definition, exit_text)
    result, call = await assess(monkeypatch, raw, ctx, None if problem == "disagree" else raw["plan"])
    assert call.await_count == int(problem in {None, "disagree"})
    if problem:
        assert result.severity == "warning" and not result.calculation
    else:
        receipt = CalculationReceipt.model_validate(result.calculation)
        assert receipt.results[0].startswith("3.42857") and receipt.inputs[4].metric == "interest-free"

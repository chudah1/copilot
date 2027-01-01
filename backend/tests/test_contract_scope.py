import pytest

from app.services.calculation_rules import condition_references, references
from app.services.contract_scope import validate_scope
from app.services.contract_terms import terms
from app.services.figure_catalog import figures


def check(definition, exit_text, report, why=""):
    conditions = ("", definition, exit_text)
    written = condition_references(conditions)
    rule = terms(conditions, written, figures(written, "c"))
    assert rule is not None
    validate_scope(written, references(fact=report), rule, why=why)


@pytest.mark.parametrize("window", [
    "Q3", "quarterly", "monthly", "first half", "September", "three months", "nine months",
    "year-to-date", "YTD", "half-year",
])
def test_partial_period_cannot_prove_an_annual_result(window):
    with pytest.raises(ValueError, match="reporting window"):
        check("Annual warranty share is claims divided by units shipped.",
              "I sell if the annual warranty share exceeds 12%.",
              f"The {window} report showed 15 claims on 90 units shipped.")


@pytest.mark.parametrize("exit_text", [
    "I sell if the annual refund share exceeds 12%.",
    "I sell if the annual wholesale warranty share exceeds 12%.",
    "I sell if that share exceeds 12% in Europe.",
    "I sell if the warranty share exceeds 12% after a second audit.",
])
def test_exit_cannot_change_the_measure_or_add_an_unverified_restriction(exit_text):
    with pytest.raises(ValueError, match="written measure"):
        check("Annual warranty share is claims divided by units shipped.", exit_text,
              "The annual report showed 15 claims on 90 units shipped.")


@pytest.mark.parametrize("definition,stop,report", [
    ("Annual warranty share is claims divided by units shipped.",
     "I sell if that share exceeds 12%.", "Fiscal year-end: 15 claims on 90 units shipped."),
    ("At quarter end I divide cash by monthly spending. Use quarterly spending divided by three.",
     "I sell if that falls below six months.", "Quarter-end cash was £120. Spending in the three months was £90."),
    ("I compare the quarterly unit price less unit cost with the same quarter last year.",
     "A year-over-year contraction of more than $5 in that spread ends it for me.",
     "Q3 unit price was $70 versus $72 in Q3 last year. Costs were $55 versus $48."),
    ("I measure the share of items on sale during the holiday quarter.",
     "I sell if the holiday share exceeds one third.", "The holiday report showed 10 items on sale out of 20."),
    ("I divide annual coverage fees by claims. This is my net cover.",
     "I exit below 1.1 times on that basis.", "For the twelve months ended June 30, fees were $90 and claims $100."),
])
def test_source_windows_and_short_references_keep_their_meaning(definition, stop, report):
    check(definition, stop, report)


@pytest.mark.parametrize("motion", ["dropped below", "fell short of", "topped"])
def test_comparison_words_are_not_a_second_population(motion):
    check("Track annual receipts per household.", f"I exit if that figure {motion} $18.",
          "Annual receipts were $45 from three households.")


@pytest.mark.parametrize("period", ["first 18 days", "first 20 days", "last 18 days", "rolling 18 days"])
def test_one_closed_window_must_match_the_report(period):
    args = ("Track the share of available tickets purchased in the first 18 days after launch.",
            "I exit if less than 40% of available tickets were sold in those 18 days.",
            f"In the {period} after launch, the theatre sold 100 of 300 available tickets.")
    if period == "first 18 days":
        check(*args)
    else:
        with pytest.raises(ValueError, match="reporting window"):
            check(*args)


@pytest.mark.parametrize("restriction", ["in France", "for wholesale customers", "on weekends"])
def test_rationale_does_not_let_an_exit_smuggle_in_a_population(restriction):
    with pytest.raises(ValueError, match="written measure"):
        check("Annual rebate share is rebates divided by sales.",
              f"I exit if that share exceeds 15% {restriction}.",
              f"Annual rebates were $70 or 20% of total sales, including purchases {restriction}.",
              why=f"The product is popular {restriction}.")


@pytest.mark.parametrize("why, definition, stop, report", [
    ("We need to replace old machines without buying replacements.",
     "Compare annual units made with units retired, excluding purchases.",
     "I sell when organic machine replacement is below 85% in a year.",
     "The machine division made 100 units, retired 140 units and purchased 50."),
    ("I care what each sale contributes.",
     "Compare profit per order at the presale with last year's quarter.",
     "I exit on a drop of more than 20% per sale.",
     "For the quarter, profit on orders fell despite higher volume."),
    ("I expect the expansion to be affordable.",
     "Compare annual operating costs for the new factory against the old one.",
     "I would exit if expansion added over $5m to the annual bill.",
     "The new factory had operating costs of $20m compared with $12m for the old one."),
    ("The firm disputes the original treatment.",
     "Track the share of the contract price withheld after the decision.",
     "If that final deduction exceeds 20% of contract price I sell.",
     "The final decision deducts $9 from the $30 contract price."),
])
def test_derived_result_names_require_anchors(why, definition, stop, report):
    check(definition, stop, report, why)


@pytest.mark.parametrize("stop", [
    "I exit if annual wholesale margins are below 5%.",
    "I exit on a drop of more than 20% per client.",
    "I exit if that final penalty exceeds 20% of contract price.",
    "I exit if that final deduction exceeds 20% of net income.",
    "If that French deduction exceeds 20% of contract price I sell.",
])
def test_mentioning_an_unrelated_measure_in_why_or_the_report_is_not_enough(stop):
    with pytest.raises(ValueError, match="written measure"):
        check("Track the share of contract price withheld after the decision.", stop,
              "For French orders the decision deducts $9 from a $30 contract price. "
              "Wholesale margins are 5% and net income was $100 per client.",
              "French sales, wholesale margins and net income per client matter.")


@pytest.mark.parametrize("extra", ["in Europe", "on weekends", "for corporate customers"])
def test_valid_derived_name_does_not_license_a_new_segment(extra):
    with pytest.raises(ValueError, match="written measure"):
        check("Compare annual units made with units retired, excluding purchases.",
              f"I sell when organic machine replacement is below 85% {extra}.",
              f"The machine division made 100 units {extra}, retired 140 and purchased 50.",
              f"We need to replace old machines {extra}.")


def test_first_full_period_is_not_interchangeable_with_later_periods():
    args = ("Count orders placed through local partners.",
            "I sell if orders fell short of 500 orders in the first full year.")
    check(*args, "The first full year recorded 340 orders through local partners.")
    with pytest.raises(ValueError, match="reporting window"):
        check(*args, "The second full year recorded 340 orders through local partners.")

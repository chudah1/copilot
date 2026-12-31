from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.schemas.research_idea import ResearchIdeaCompany
from app.services import idea_figures as figures


def company(ticker, name):
    return ResearchIdeaCompany(ticker=ticker, name=name, role="Devices", connection="Sells devices.",
                               check="Are customers renewing?")


APPLE = company("AAPL", "Apple Inc.")
MICROSOFT = company("MSFT", "Microsoft Corp")


def _fact(value, year, *, q1=False):
    return {
        "fy": year, "fp": "Q1" if q1 else "FY",
        "val": value, "start": f"{year}-01-01", "end": f"{year}-03-31" if q1 else f"{year}-12-31",
        "filed": f"{year}-04-30" if q1 else f"{year + 1}-02-01",
        "accn": f"0000000001-{year % 100:02}-00000{2 if q1 else 1}", "form": "10-Q" if q1 else "10-K",
    }


@pytest.fixture
def facts(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=timezone.utc):
            return cls(2025, 6, 20, tzinfo=tz)

    monkeypatch.setattr(figures, "datetime", Clock)
    payload = {
        "cik": 1, "facts": {"us-gaap": {
            "Revenues": {"units": {"USD": [_fact(100, 2023), _fact(120, 2024), _fact(1_200_000_000, 2025, q1=True),
                                           _fact(900, 2025)]}},
            "NetIncomeLoss": {"units": {"USD": [_fact(-5, 2024), _fact(0, 2025, q1=True)]}},
        }},
    }
    lookup = AsyncMock(return_value=("0000000001", payload))
    monkeypatch.setattr(figures, "get_company_facts", lookup)
    return lookup


async def ask(question, *companies):
    request = figures.figure_request(question)
    assert request
    return await figures.filing_idea(question, request, list(companies or (APPLE,)))


@pytest.mark.parametrize("question", [
    "How do Apple and Microsoft make money?",
    "What is revenue growth?",
    "WHAT IS REVENUE GROWTH?",
    "What IS revenue?",
    "IS revenue?",
    "What was TOTAL revenue?",
    "What was revenue for LAST year?",
    "What is AN operating margin?",
    "How FAST did revenue grow?",
    "What was fast revenue in 2024?",
    "What is USD revenue?",
    "What is an operating margin?",
    "How do streaming services generate revenue?",
    "What is the difference between revenue and net income?",
    "What is a company's operating cash flow?",
    "What does revenue growth mean for banks?",
    "Why did Apple's revenue fall today?",
    "How does the iPhone affect Apple's revenue?",
    "What are the drivers of revenue growth at Apple?",
    "Why is everyone suddenly interested in nuclear power?",
    "Will Apple's revenue grow next quarter?",
    "What is the forecast for MSFT operating margin?",
    "Did Netflix miss revenue expectations?",
    "Was Netflix revenue above consensus?",
])
def test_background_news_or_forecasts_are_not_metric_lookups(question):
    assert figures.figure_request(question) is None


@pytest.mark.parametrize(("question", "ticker", "name"), [
    ("What was FAST revenue in 2024?", "FAST", "Fastenal Co"),
    ("ON's 2024 revenue", "ON", "ON Semiconductor Corp"),
    ("ON FY2024 revenue", "ON", "ON Semiconductor Corp"),
    ("What was revenue for ON in 2024?", "ON", "ON Semiconductor Corp"),
])
async def test_uppercase_listing_survives_filler_removal(facts, question, ticker, name):
    issuer = company(ticker, name)
    assert figures.direct_figure(question, [issuer])
    answer = await ask(question, issuer)
    assert f"{ticker}: revenue was $120" in answer.explanation
    facts.assert_awaited_once_with(ticker)


async def test_uppercase_modifier_is_not_a_listing(facts):
    question = "How FAST did Apple revenue grow?"
    assert "20.00%" in (await ask(question)).explanation
    assert not figures.direct_figure(question, [company("FAST", "Fastenal Co")])
    facts.assert_awaited_once_with("AAPL")


async def test_cannot_ignore_explicit_symbol_when_model_returns_a_different_company(facts):
    with pytest.raises(figures.FigureUnavailable):
        await ask("What was FAST revenue in 2024?", APPLE)
    facts.assert_not_awaited()


@pytest.mark.parametrize(("question", "metric", "period", "year", "amount"), [
    ("How much did AAPL bring in during FY2024?", "revenue", "annual", 2024, "$120"),
    ("How much has Apple brought in last quarter?", "revenue", "quarterly", None, "$1.2 billion"),
    ("How did AAPL revenue grow?", "revenue_growth", "annual", None, "20.00%"),
    ("How did Apple's sales change in 2024?", "revenue_growth", "annual", 2024, "20.00%"),
])
async def test_proposed_figure_uses_original_words_and_filed_sources(facts, question, metric, period, year, amount):
    assert figures.figure_request(question) is None
    request = figures.checked_figure_request(question, metric)
    assert request == figures.FigureRequest(metric, period, year)
    idea = await figures.filing_idea(question, request, [APPLE])
    assert idea.question == question and idea.mode == "filing"
    assert amount in idea.explanation
    assert all(source.url.startswith("https://www.sec.gov/Archives/") for source in idea.sources)
    facts.assert_awaited_once_with("AAPL")


@pytest.mark.parametrize(("question", "metric"), [
    ("How much did Apple bring in?", "net_income"),
    ("How did AAPL revenue grow?", "revenue"),
    ("What did Apple earn last quarter?", "net_income"),
    ("What was Apple worth?", "revenue"),
    ("Apple", "revenue"),
    ("How much did Apple make?", "revenue"),
    ("What is revenue?", "revenue"),
    ("What does Apple's revenue mean?", "revenue"),
    ("Did Netflix miss revenue expectations?", "revenue"),
    ("Was Netflix revenue above consensus?", "revenue"),
    ("Why did Apple's revenue grow?", "revenue_growth"),
    ("How did AAPL revenue grow according to forecasts?", "revenue_growth"),
    ("How much will Apple bring in next year?", "revenue"),
    ("Apple revenue growth YoY", "revenue"),
    ("Apple revenue and net income", "net_income"),
    ("Apple revenue and net income", "revenue"),
    ("AAPL revenue in Q1", "revenue"),
    ("Apple first quarter revenue", "revenue"),
    ("Apple quarterly revenue for 2024", "revenue"),
    ("Apple revenue in 2024 and 2023", "revenue"),
    ("Apple annual and quarterly revenue", "revenue"),
    ("Apple last quarter revenue TTM", "revenue"),
    ("Apple TTM revenue for FY2024", "revenue"),
    ("How much did Apple bring in over 6 months?", "revenue"),
    ("How much did Apple bring in this quarter?", "revenue"),
    ("AAPL YTD revenue", "revenue"),
    ("Apple revenue FY2099", "revenue"),
])
def test_model_cannot_resolve_ambiguous_metrics_or_periods_by_guessing(question, metric):
    with pytest.raises(figures.FigureUnavailable):
        figures.checked_figure_request(question, metric)


@pytest.mark.parametrize(("question", "request_key", "period", "year"), [
    ("Apple 2024 revenue", "net_income", "annual", 2024),
    ("Apple 2024 revenue", "revenue", "annual", 2023),
    ("Apple 2024 revenue", "revenue", "annual", None),
    ("AAPL annual revenue", "revenue", "quarterly", None),
    ("AAPL TTM revenue", "revenue", "annual", None),
    ("Apple", "net_income", "annual", None),
    ("How much did Apple Services bring in?", "revenue", "annual", None),
    ("How much did Apple bring in from China?", "revenue", "annual", None),
    ("How did Apple iPhone revenue grow?", "revenue_growth", "annual", None),
    ("How much did MSFT bring in during FY2024?", "revenue", "annual", 2024),
])
async def test_filing_rechecks_metric_period_and_issuer_before_getting_facts(
    facts, question, request_key, period, year,
):
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, figures.FigureRequest(request_key, period, year), [APPLE])
    facts.assert_not_awaited()


async def test_quarterly_answer_uses_filed_facts_and_sources_only(facts):
    idea = await ask("What was Apple's latest quarterly revenue?")
    assert idea.mode == "filing" and str(idea.checked_on) == "2025-06-20"
    assert idea.companies == [APPLE.model_copy(update={
        "role": "Revenue", "connection": "AAPL · Quarter ended 31 Mar 2025",
        "check": "How much does the business sell?",
    })]
    assert "$1.2 billion" in idea.explanation and "quarter ended 31 Mar 2025" in idea.explanation
    assert len(idea.sources) == 1
    source = idea.sources[0]
    assert "30 Apr 2025" in source.title and "AAPL" in source.title
    assert source.url == "https://www.sec.gov/Archives/edgar/data/1/000000000125000002/0000000001-25-000002-index.htm"
    facts.assert_awaited_once_with("AAPL")


async def test_comparisons_include_each_issuer_and_every_growth_input(facts):
    _, data = facts.return_value
    facts.side_effect = [("1", data), ("2", {**data, "cik": 2})]
    idea = await ask("Compare Apple and Microsoft revenue growth", APPLE, MICROSOFT)
    assert "AAPL" in idea.explanation and "MSFT" in idea.explanation
    assert idea.explanation.count("20.00%") == 2
    assert len({s.url for s in idea.sources}) == 4
    assert "31 Dec 2024" in idea.explanation


@pytest.mark.parametrize(("question", "amount", "end"), [
    ("How much net income did Apple report last year?", "-$5", "31 Dec 2024"),
    ("What was AAPL net income last quarter?", "$0", "31 Mar 2025"),
    ("What was Apple’s revenue for FY2023?", "$100", "31 Dec 2023"),
    ("AAPL annual revenue", "$120", "31 Dec 2024"),
])
async def test_requested_fiscal_period_not_today_or_a_future_filing(facts, question, amount, end):
    result = await ask(question)
    assert amount in result.explanation and end in result.explanation
    assert "$900" not in result.explanation


@pytest.mark.parametrize("question", ["AAPL revenue YoY", "Apple year-over-year sales", "Apple sales year on year"])
async def test_year_over_year_requests_return_growth_not_totals(facts, question):
    answer = await ask(question)
    assert "20.00%" in answer.explanation and "$120" not in answer.explanation


async def test_issuer_fiscal_label_takes_priority_over_calendar_year_and_comparatives(facts):
    tags = facts.return_value[1]["facts"]["us-gaap"]
    current = {**_fact(150, 2024), "start": "2024-02-01", "end": "2025-01-31", "filed": "2025-03-10"}
    prior = {**current, "start": "2023-02-01", "end": "2024-01-31", "val": 125}
    tags["Revenues"]["units"]["USD"] = [current, prior]
    answer = await ask("Apple FY2024 revenue")
    assert "$150" in answer.explanation and "31 Jan 2025" in answer.explanation
    # A comparative row alone cannot identify this issuer's fiscal year.
    tags["Revenues"]["units"]["USD"] = [prior]
    with pytest.raises(figures.FigureUnavailable):
        await ask("Apple fiscal year 2024 revenue")


@pytest.mark.parametrize("question", [
    "What was Apple's iPhone revenue?", "Apple revenue in the UK?", "What was Apple revenue Q2 2024?",
    "Compare Apple and Microsoft revenue", "What was Apple's adjusted net income?",
    "What was Microsoft's revenue?", "What was Apple's quarterly revenue in 2020?",
    "Apple revenue and free cash flow", "Apple revenue in 2032?", "Apple revenue per share?",
    "Apple net income YoY", "Apple revenue as a percentage",
])
async def test_unsupported_scope_does_not_silently_become_a_company_total(facts, question):
    with pytest.raises(figures.FigureUnavailable, match="We couldn’t"):
        await ask(question)
    facts.assert_not_awaited()


@pytest.mark.parametrize("question", [
    "What was Apple's revenue in 1999?", "What's Apple's latest operating margin?",
    "What is Apple's trailing 12 months revenue?",
])
async def test_missing_figures_never_become_a_different_period_or_zero(facts, question):
    with pytest.raises(figures.FigureUnavailable):
        await ask(question)


async def test_wrong_cik_or_missing_second_company_does_not_return_a_partial_answer(facts):
    record = facts.return_value
    for wrong in [None, ("2", record[1])]:
        facts.side_effect = [record, wrong]
        with pytest.raises(figures.FigureUnavailable):
            await ask("Compare Apple and Microsoft revenue", APPLE, MICROSOFT)


async def test_generic_name_fragment_cannot_establish_company_identity(facts):
    with pytest.raises(figures.FigureUnavailable):
        await ask("What is the latest energy revenue?", company("ABC", "Example Energy Inc"))
    facts.assert_not_awaited()


@pytest.mark.parametrize("text", ["What was Apple.DE's revenue in 2024?", "What was Apple's DE revenue?"])
async def test_market_qualifier_is_not_an_issuer_suffix(facts, text):
    with pytest.raises(figures.FigureUnavailable):
        await ask(text)
    facts.assert_not_awaited()


@pytest.mark.parametrize("typed", ["DUAL.A", "DUAL-A"])
async def test_class_a_suffix_is_not_an_article(facts, typed):
    answer = await ask(f"What was {typed} revenue in 2024?", company("DUAL-A", "Twin Inc"))
    assert "DUAL-A" in answer.explanation


@pytest.mark.parametrize("text", [
    "Compare Apple and Johnson & Johnson revenue in 2024",
    "Compare Apple, Microsoft and JNJ revenue in 2024",
])
async def test_issuer_boundaries_in_comparisons(facts, text):
    companies = [APPLE, company("JNJ", "Johnson & Johnson")]
    if "Microsoft" in text:
        companies.append(MICROSOFT)
    answer = await ask(text, *companies)
    assert all(c.ticker in answer.explanation for c in companies)


@pytest.mark.parametrize(("question", "mention", "ticker"), [
    ("What is the revenue for a company in 2024?", "a", "A"),
    ("Show me revenue for the year 2024", "for", "FOR"),
    ("2024 Apple and A revenue", "Apple", "AAPL"),
    ("Apple, FAST revenue 2024", "Apple", "AAPL"),
    ("Apple.DE. revenue in 2024", "Apple.DE.", "AAPL"),
    ("Apple.DE Inc revenue in 2024", "Apple.DE Inc", "AAPL"),
    ("Apple 2024 revenue in %", "Apple", "AAPL"),
])
async def test_mention_cannot_absorb_scope_or_invent_an_issuer(facts, question, mention, ticker):
    request = figures.FigureRequest("revenue", "annual", 2024, (mention,))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, request, [company(ticker, "Apple Inc.")])
    facts.assert_not_awaited()


@pytest.mark.parametrize(("question", "metric"), [
    ("Apple gross profit as a percentage of sales in 2024", "gross_margin"),
    ("Apple operating profit divided by revenue in 2024", "operating_margin"),
    ("Apple current assets divided by current liabilities in 2024", "current_ratio"),
    ("What was Apple's cash from operations in 2024?", "operating_cash_flow"),
])
def test_unambiguous_metric_formulas_route_without_trusting_a_model(question, metric):
    expected = figures.FigureRequest(metric, "annual", 2024)
    assert figures.figure_request(question) == expected
    assert figures.checked_figure_request(question, metric) == expected
    assert figures.direct_figure(question, [APPLE])


@pytest.mark.parametrize(("question", "metric", "expected"), [
    ("What percentage of Apple's net sales remained after cost of goods sold in 2024?", "gross_margin", "40.00%"),
    ("Apple gross profit as a percentage of revenue in FY2024", "gross_margin", "40.00%"),
    ("Apple operating income as a share of consolidated net sales in 2024", "operating_margin", "25.00%"),
    ("What percent of Apple's net revenue was left after cost of sales in 2024?", "gross_margin", "40.00%"),
    ("Apple operating margin for 2024 expressed as a percent of sales", "operating_margin", "25.00%"),
    ("What was the ratio of Apple's current assets to current liabilities at FY2024 year-end?",
     "current_ratio", "1.50×"),
    ("Apple current assets divided by current liabilities in 2024", "current_ratio", "1.50×"),
    ("At the end of Apple's fiscal 2024, how many dollars of current assets did it have for each dollar of current liabilities?",
     "current_ratio", "1.50×"),
    ("Apple operating cash flow minus capex in 2024", "free_cash_flow", "$50"),
    ("How much free cash flow did Apple generate in FY2024, defined as cash from operations less capital spending?",
     "free_cash_flow", "$50"),
    ("How much cash did Apple generate from operating activities in 2024?", "operating_cash_flow", "$62"),
    ("Show cash provided by operations for Apple for FY2024", "operating_cash_flow", "$62"),
    ("By what percentage did Apple's FY2024 sales increase from FY2023?", "revenue_growth", "20.00%"),
    ("By what percent did Apple's 2024 sales grow or shrink from 2023?", "revenue_growth", "20.00%"),
])
async def test_financial_definitions_bind_to_the_same_filed_metric(facts, question, metric, expected):
    tags = facts.return_value[1]["facts"]["us-gaap"]
    for tag, amount in (("GrossProfit", 48), ("OperatingIncomeLoss", 30), ("AssetsCurrent", 90),
                        ("LiabilitiesCurrent", 60), ("NetCashProvidedByUsedInOperatingActivities", 62),
                        ("PaymentsToAcquirePropertyPlantAndEquipment", 12)):
        row = _fact(amount, 2024)
        if tag in {"AssetsCurrent", "LiabilitiesCurrent"}:
            row.pop("start")
        tags[tag] = {"units": {"USD": [row]}}
    request = figures.FigureRequest(metric, "annual", 2024, ("Apple",))
    answer = await figures.filing_idea(question, request, [APPLE])
    assert answer.question == question and expected in answer.explanation
    assert len(answer.sources) == (2 if metric == "revenue_growth" else 1)


@pytest.mark.parametrize(("question", "metric"), [
    ("Apple gross profit as a percentage of operating income in FY2024", "gross_margin"),
    ("Apple operating profit as a share of consolidated assets in 2024", "operating_margin"),
    ("Apple adjusted operating income as a share of net revenue in 2024", "operating_margin"),
    ("Apple operating income as a share of foreign net sales in 2024", "operating_margin"),
    ("Apple gross profit as a percentage of sales in FY2024", "operating_margin"),
    ("Apple gross margin and revenue in 2024", "gross_margin"),
    ("Apple gross margin as a percentage of sales in dollars in 2024", "gross_margin"),
    ("Apple gross margin as a percentage of UK sales in 2024", "gross_margin"),
    ("Apple profit as a percentage of revenue in 2024", "net_income"),
    ("Apple net income in 2024 as a percentage of sales", "net_income"),
    ("What percentage of Apple sales was spent on cost of goods sold in 2024?", "gross_margin"),
    ("Apple current liabilities divided by current assets in 2024", "current_ratio"),
    ("Apple current assets minus current liabilities in 2024", "current_ratio"),
    ("Apple dollars of current liabilities per dollar of current assets in 2024", "current_ratio"),
    ("Apple free cash flow defined as operating cash flow less dividends in 2024", "free_cash_flow"),
    ("Apple operating cash flow minus maintenance capex in 2024", "free_cash_flow"),
    ("Apple net income defined as operating cash flow minus capex in 2024", "net_income"),
    ("Apple current ratio expressed as a percentage in 2024", "current_ratio"),
    ("Apple cash from investing activities in 2024", "operating_cash_flow"),
    ("Apple cash generated from services operations in 2024", "operating_cash_flow"),
    ("Apple cash from operations per share in 2024", "operating_cash_flow"),
    ("Apple cash from operations in FY2024", "free_cash_flow"),
    ("Apple 2024 sales change from 2022", "revenue_growth"),
    ("How did Apple FY24 sales growth change versus FY23?", "revenue_growth"),
    ("Apple non-GAAP net income FY2024", "net_income"),
    ("Show Apple sales across Europe for 2024", "revenue"),
    ("Apple 2024 sales change from 2025", "revenue_growth"),
    ("Apple 2024 sales change from Q4 2023", "revenue_growth"),
    ("Apple 2024 sales from 2023", "revenue_growth"),
    ("Apple 2024 sales increase from 2023 in dollars", "revenue_growth"),
])
async def test_wrong_definition_or_period_never_reaches_filings(facts, question, metric):
    request = figures.FigureRequest(metric, "annual", 2024, ("Apple",))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, request, [APPLE])
    facts.assert_not_awaited()


@pytest.mark.parametrize("question", [
    "What did Apple and Microsoft each report in net income for FY2024?",
    "Show net income for both Apple and Microsoft in 2024.",
    "What was net income for Apple and Microsoft respectively in FY2024?",
    "What did Apple and Microsoft earn in net income for their respective fiscal 2024 years?",
])
async def test_shared_metric_applies_to_each_verified_issuer(facts, question):
    request = figures.FigureRequest("net_income", "annual", 2024, ("Microsoft", "Apple"))
    answer = await figures.filing_idea(question, request, [MICROSOFT, APPLE])
    assert answer.explanation.count("net income was -$5") == 2
    assert facts.await_count == 2


@pytest.mark.parametrize(("question", "metric"), [
    ("Apple, fiscal 2024: how much revenue was there?", "revenue"),
    ("Show total sales across Apple for FY2024", "revenue"),
    ("What did Apple generate in sales across the whole company in 2024?", "revenue"),
    ("How much GAAP net income did Apple earn for the fiscal year it calls FY2024?", "net_income"),
])
async def test_company_wide_phrasing_preserves_filing_scope(facts, question, metric):
    request = figures.FigureRequest(metric, "annual", 2024, ("Apple",))
    answer = await figures.filing_idea(question, request, [APPLE])
    assert ("-$5" if metric == "net_income" else "$120") in answer.explanation


async def test_ticker_prefix_is_part_of_a_verified_legal_name(facts):
    issuer = company("ABC", "ABC Industries Inc.")
    request = figures.FigureRequest("revenue", "annual", 2024, ("ABC Industries",))
    answer = await figures.filing_idea("Show ABC Industries sales for 2024", request, [issuer])
    assert "$120" in answer.explanation


async def test_possessive_can_be_in_the_copied_span_or_part_of_the_name(facts):
    companies = [company("TY", "Twin Yard Inc."), company("MS", "Macy's Inc.")]
    question = "What were Twin-Yard’s and Macy's revenues for 2024?"
    request = figures.FigureRequest("revenue", "annual", 2024, ("Twin-Yard’s", "Macy's"))
    answer = await figures.filing_idea(question, request, companies)
    assert answer.explanation.count("revenue was $120") == 2


@pytest.mark.parametrize(("question", "metric"), [
    ("Apple revenue from Microsoft in FY2024", "revenue"),
    ("Apple sales to Microsoft in 2024", "revenue"),
    ("Compare Apple FY2023 to Microsoft FY2024 revenue growth", "revenue_growth"),
    ("What was the total revenue across Apple and Microsoft in FY24?", "revenue"),
    ("Apple and Microsoft each reported revenue for 2023 and 2024", "revenue"),
    ("Apple and Microsoft each division revenue in FY2024", "revenue"),
    ("Apple and Microsoft revenue and growth in FY2024", "revenue_growth"),
    ("Apple and Microsoft revenue in 2024 and 2023 respectively", "revenue_growth"),
])
async def test_two_issuers_do_not_imply_two_company_totals(facts, question, metric):
    request = figures.FigureRequest(metric, "annual", 2024, ("Apple", "Microsoft"))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, request, [APPLE, MICROSOFT])
    facts.assert_not_awaited()


async def test_two_named_fiscal_years_need_the_exact_prior_period(facts):
    question = "Apple revenue growth from FY2023 to FY2024"
    request = figures.FigureRequest("revenue_growth", "annual", 2024, ("Apple",))
    assert "20.00%" in (await figures.filing_idea(question, request, [APPLE])).explanation
    rows = facts.return_value[1]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    rows[0]["fy"] = 2022
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, request, [APPLE])


async def test_latest_lookup_does_not_accept_stale_results_but_explicit_history_does(facts):
    rows = facts.return_value[1]["facts"]["us-gaap"]
    rows["Revenues"]["units"]["USD"] = [_fact(100, 2022)]
    rows.pop("NetIncomeLoss")
    with pytest.raises(figures.FigureUnavailable, match="recent"):
        await ask("What is Apple's latest revenue?")
    assert "$100" in (await ask("What was Apple's 2022 revenue?")).explanation


async def test_four_quarters_include_all_sec_sources(facts):
    rows = facts.return_value[1]["facts"]["us-gaap"]
    quarters = [
        {**_fact(100, 2024, q1=True), "start": f"2024-{start}", "end": f"2024-{end}",
         "filed": "2025-02-01", "accn": f"0000000001-24-00000{n}"}
        for n, (start, end) in enumerate([("04-01", "06-30"), ("07-01", "09-30"), ("10-01", "12-31")])
    ]
    rows["Revenues"]["units"]["USD"] = [*quarters, _fact(200, 2025, q1=True)]
    idea = await ask("What was Apple's trailing 12 months revenue?")
    assert "$500" in idea.explanation and "12 months ended 31 Mar 2025" in idea.explanation
    assert len(idea.sources) == 4


async def test_sec_outage_has_no_provider_or_user_details(facts):
    facts.side_effect = TimeoutError("private provider error")
    with pytest.raises(figures.FigureUnavailable, match="We couldn’t reach") as caught:
        await ask("What was Apple's revenue?")
    assert "private" not in str(caught.value)

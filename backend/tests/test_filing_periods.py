"""The user's words and the cited filings must agree with the proposed period."""
import pytest

from app.services import idea_figures as figures
from tests.test_idea_figures import APPLE, _fact, facts


async def test_short_fiscal_year_tracks_the_label_not_the_calendar_year(facts):
    rows = facts.return_value[1]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    rows[:] = [{**_fact(150, 2024), "start": "2024-02-01", "end": "2025-01-31", "filed": "2025-03-10"}]
    question = "How much revenue did Apple report in FY24?"
    request = figures.FigureRequest("revenue", "annual", 2024, ("Apple",))
    answer = await figures.filing_idea(question, request, [APPLE])
    assert "31 Jan 2025" in answer.explanation and "$150" in answer.explanation


@pytest.mark.parametrize("text", ["sales growth from fiscal 2022 to fiscal 2023",
                                  "fy23 sales growth versus fy22",
                                  "revenue growth in fiscal year 2023 vs fiscal year 2022"])
async def test_consecutive_growth_endpoints_allow_fiscal_labels_on_both_years(facts, text):
    rows = facts.return_value[1]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    rows.append(_fact(80, 2022))
    request = figures.FigureRequest("revenue_growth", "annual", 2023, ("Apple",))
    answer = await figures.filing_idea(f"Apple {text}", request, [APPLE])
    assert "25.00%" in answer.explanation and "31 Dec 2023" in answer.explanation


@pytest.mark.parametrize("end", ["August 31, 2024", "31 Aug 2024", "2024-08-31"])
async def test_requested_full_year_end_must_equal_the_actual_filed_date(facts, end):
    rows = facts.return_value[1]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    question = f"Apple revenue for the year ended {end}"
    request = figures.FigureRequest("revenue", "annual", 2024, ("Apple",))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question, request, [APPLE])
    rows[:] = [{**_fact(85, 2024), "start": "2023-09-01", "end": "2024-08-31", "filed": "2024-10-10"}]
    answer = await figures.filing_idea(question, request, [APPLE])
    assert "31 Aug 2024" in answer.explanation and "$85" in answer.explanation


@pytest.mark.parametrize(("period", "year"), [
    ("FY23", 2024), ("FY99", 2099), ("FY24", None), ("FY24 or FY25", 2024),
    ("24", 2024), ("FY24 Q2", 2024), ("the year ending 31 February 2024", 2024),
    ("the year ending June 30, 2024", 2023), ("the year ended June 30, 2024 and 2023", 2024),
    ("the previous fiscal year ended August 31, 2023", 2023),
    ("this year ended December 31, 2024", 2024),
])
async def test_short_or_dated_period_must_be_valid_and_match_proposal(facts, period, year):
    request = figures.FigureRequest("revenue", "annual", year, ("Apple",))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(f"Apple revenue for {period}", request, [APPLE])
    facts.assert_not_awaited()


@pytest.mark.parametrize("period", [
    "FY22 vs FY23", "FY23 versus FY21", "from fiscal 2023 to fiscal 2022",
    "from FY20 to FY23", "in FY23 and FY22", "FY23 vs FY22 vs FY21", "FY22 to FY24",
])
async def test_growth_never_inverts_or_ignores_an_endpoint(facts, period):
    request = figures.FigureRequest("revenue_growth", "annual", 2023, ("Apple",))
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(f"Apple sales growth {period}", request, [APPLE])
    facts.assert_not_awaited()


async def test_end_of_calendar_year_is_not_an_earlier_fiscal_year_end(facts):
    tags = facts.return_value[1]["facts"]["us-gaap"]
    tags.clear()
    row = {**_fact(120, 2024), "start": "2023-10-01", "end": "2024-09-30", "filed": "2024-11-01"}
    tags["Revenues"] = {"units": {"USD": [row]}}
    for tag, value in (("AssetsCurrent", 90), ("LiabilitiesCurrent", 60)):
        tags[tag] = {"units": {"USD": [{**row, "start": None, "val": value}]}}
    request = figures.FigureRequest("current_ratio", "annual", 2024, ("Apple",))
    question = "What was Apple current ratio at the end of "
    with pytest.raises(figures.FigureUnavailable):
        await figures.filing_idea(question + "2024?", request, [APPLE])
    answer = await figures.filing_idea(question + "FY24?", request, [APPLE])
    assert "30 Sep 2024" in answer.explanation


async def test_future_filing_asks_for_a_reported_result(facts):
    request = figures.FigureRequest("revenue", "annual", 2032, ("Apple",))
    with pytest.raises(figures.FigureUnavailable, match="forecast"):
        await figures.filing_idea("What is the forecast for Apple's FY2032 revenue?", request, [APPLE])
    facts.assert_not_awaited()


async def test_legacy_lookup_binds_short_fiscal_year_before_retrieval(facts):
    question = "AAPL FY 23 revenue"
    request = figures.checked_figure_request(question, "revenue")
    assert request.year == 2023
    assert "$100" in (await figures.filing_idea(question, request, [APPLE])).explanation
    with pytest.raises(figures.FigureUnavailable):
        figures.checked_figure_request("AAPL revenue for FY99", "revenue")

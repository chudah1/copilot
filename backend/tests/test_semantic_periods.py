import pytest

from app.services.semantic_periods import required_periods


QUARTERS = "Two quarters in a row below €20m apiece and I sell."
HALVES = "Two successive fiscal halves under 78% and I exit."


@pytest.mark.parametrize("stop", [
    "I sell below 80%.", "I sell if the payback exceeds 36 months.",
    "Over 2 years of runway is my limit.", "I sell above 10% of running costs.",
    "I sell below 2 quarters of runway.", "I sell below 5% retention after 12 months.",
    "One full fiscal year under 50% and I sell.",
])
def test_one_result_needs_no_calendar(stop):
    assert required_periods(stop, 1, "") == ()


def test_shared_half_heading_identifies_a_pair_of_results():
    event = ("Separate figures for the first and second halves, in millions. "
             "Capacity was 12 and 13; usage was 7 and 8 respectively.")
    assert required_periods(HALVES, 2, event) == ("first half", "second half")


@pytest.mark.parametrize("event, labels", [
    ("Balances at the preceding 31 December, 31 March and 30 June respectively: 8, 9, 11.",
     ("31 March", "30 June")),
    ("As at 31 Dec, 31 Mar, 30 Jun: 8, 9, 11.", ("31 Mar", "30 Jun")),
    ("Quarterly levels: September 30, December 31: 9, 11.", ("September 30", "December 31")),
    ("Q1 2026: 11; Q4 2025: 9.", ("Q4 2025", "Q1 2026")),
])
def test_quarter_ends_are_chronological_and_drop_the_opening_balance(event, labels):
    assert required_periods(QUARTERS, 2, event) == labels


def test_count_and_comparison_do_not_conflict():
    assert required_periods("Over 10% in 3 consecutive quarters and I sell.", 3,
                            "Q2: 10, Q3: 14, Q4: 17.") == ("Q2", "Q3", "Q4")


@pytest.mark.parametrize("stop,count", [
    (HALVES, 1), (QUARTERS, 1), (QUARTERS, 3), ("I exit below 45%.", 2),
    ("I exit below 45% for two quarters.", 2), ("Below 20 for 2 successive months.", 2),
    ("Combined sales under 40 for two consecutive quarters.", 2),
    ("Two adjacent reported quarters total less than 40.", 2),
    ("I sell if the average over two consecutive quarters dips below 20.", 2),
    ("I sell below 15 for two quarters in a row or three consecutive quarters below 20.", 2),
    ("Below 20 for five consecutive quarters.", 5),
])
def test_count_must_match_a_single_supported_run(stop, count):
    with pytest.raises(ValueError):
        required_periods(stop, count, "Q1: 4, Q2: 6, Q3: 7.")


@pytest.mark.parametrize("event", [
    "A single quarter with sales of 12.", "Q1: 12, Q1: 9.", "Q1: 12, Q3: 9.",
    "Q4 2024: 8, Q1 2026: 9.", "Q1 2026: 8, Q2: 9.",
    "30 March and 30 June: 12, 9.", "31 March and 31 July: 12, 9.",
    "Q1: 12, Q2 expected to be 9.",
    "Q1 and Q2 combined generated 70 and 80 in the two regions.",
])
def test_ambiguous_or_incomplete_quarters_do_not_count(event):
    with pytest.raises(ValueError):
        required_periods(QUARTERS, 2, event)


@pytest.mark.parametrize("event", [
    "The first half showed 7 and 8.", "Across both halves combined sales were 10.",
    "The first and second halves together generated 10.",
    "The combined sales and costs for the first and second halves were 10 and 8.",
    "We forecast 3 and 4 for the first and second halves.",
])
def test_unclear_or_combined_halves_do_not_count(event):
    with pytest.raises(ValueError):
        required_periods(HALVES, 2, event)

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.schemas.research_idea import ResearchIdeaCompany
from app.services import idea_quotes as quotes, research_valuation
from app.services.idea_figures import FigureUnavailable


APPLE = ResearchIdeaCompany(ticker="AAPL", name="Apple Inc.", role="Devices",
                            connection="Customers buy devices.", check="Are services growing?")
QUESTION = "What was Apple's last closing price?"


@pytest.fixture
def provider(monkeypatch):
    class Clock(datetime):
        hour_utc = 22

        @classmethod
        def now(cls, tz=timezone.utc):
            return cls(2025, 5, 5, cls.hour_utc, tzinfo=tz)

    monkeypatch.setattr(quotes, "datetime", Clock)
    monkeypatch.setattr(settings, "research_quotes_enabled", True)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", "test")
    profile = AsyncMock(return_value={"listed_symbols": ["AAPL"], "exchange": "Nasdaq"})
    monkeypatch.setattr(quotes, "get_company_profile", profile)
    lookup = AsyncMock(return_value={
        "Meta Data": {"2. Symbol": "AAPL"},
        "Time Series (Daily)": {
            "2025-05-05": {"4. close": "142.25", "5. adjusted close": "91"},
            "2025-05-02": {"4. close": "141.01", "5. adjusted close": "89"},
        },
    })
    monkeypatch.setattr(research_valuation, "_alpha_vantage_request", lookup)
    monkeypatch.setattr(research_valuation, "_close_series", research_valuation.TTLCache(ttl_seconds=3600))
    return profile, lookup


@pytest.mark.parametrize("question", [
    QUESTION, "AAPL price", "What's Apple's stock price?", "What did AAPL close at?",
    "How much is Apple stock?", "What was the price of Apple shares last year?",
    "What was AAPL trading at yesterday?", "AAPL closing price today", "What's Apple's latest share price?",
    "How much does Apple stock cost?", "What is AAPL’s price?",
])
def test_direct_price_lookups_include_historical_requests_to_reject(question):
    assert quotes.quote_request(question)


@pytest.mark.parametrize("question", [
    "Why did Nvidia fall yesterday?", "Why did Nvidia's share price tumble today?",
    "What caused Apple's stock price to move?", "Why is Apple trading at a premium?",
    "How does Apple price its devices?", "What is the price of an iPhone?",
    "What is the current price of an iPhone?", "Is Nvidia trading at a premium?",
    "How much of Apple's revenue comes from the App Store?", "What was Apple's revenue last year?",
    "Will the share price double?", "What is a stock price target?",
])
def test_not_a_quote_request(question):
    assert not quotes.quote_request(question)


@pytest.mark.parametrize(("enabled", "key"), [(True, ""), (False, "test")])
async def test_disabled_gate_prevents_profile_and_quote_lookup(provider, monkeypatch, enabled, key):
    monkeypatch.setattr(settings, "research_quotes_enabled", enabled)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", key)
    with pytest.raises(FigureUnavailable, match="We couldn’t"):
        await quotes.quote_idea(QUESTION, [APPLE])
    for lookup in provider:
        lookup.assert_not_awaited()


@pytest.mark.parametrize("profile", [
    None, {"listed_symbols": ["AAPL", "AAPL-B"], "exchange": "Nasdaq"},
    {"listed_symbols": ["MSFT"], "exchange": "NYSE"}, {"listed_symbols": ["AAPL"], "exchange": "LSE"},
])
async def test_unknown_multiclass_foreign_or_wrong_listing_never_calls_price_provider(provider, profile):
    provider[0].return_value = profile
    with pytest.raises(FigureUnavailable, match="We couldn’t"):
        await quotes.quote_idea(QUESTION, [APPLE])
    provider[1].assert_not_awaited()


@pytest.mark.parametrize(("symbol", "typed"), [("DUAL", "DUAL"), ("DUAL-A", "DUAL-A"), ("DUAL-B", "DUAL.B")])
async def test_only_explicit_class_can_get_a_close_not_a_valuation(provider, symbol, typed):
    profile = {"listed_symbols": ["DUAL", "DUAL-A", "DUAL-B"], "exchange": "NYSE", "cik": "1"}
    provider[0].return_value = profile
    provider[1].return_value["Meta Data"]["2. Symbol"] = symbol
    company = APPLE.model_copy(update={"ticker": symbol, "name": "Twin Holdings Inc", "cik": "1"})
    with pytest.raises(FigureUnavailable, match="ticker"):
        await quotes.quote_idea("What is Twin Holdings' share price?", [company])
    provider[1].assert_not_awaited()
    assert quotes.quote_request(f"{typed} price")
    answer = await quotes.quote_idea(f"What is {typed}'s share price?", [company])
    assert answer.title.startswith(symbol) and "$142.25" in answer.explanation
    assert not research_valuation.single_us_listing(profile, symbol)


@pytest.mark.parametrize("question", [
    "What was Apple's stock price in 2024?", "What's the latest MSFT stock price?",
    "What is Apple's after-hours share price?", "Apple vs Tesla share price",
    "What was Apple's closing price yesterday?", "What’s the Apple share price in euros?",
])
async def test_unsupported_qualifiers_do_not_silently_get_latest_close(provider, question):
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea(question, [APPLE])
    provider[0].assert_not_awaited()


@pytest.mark.parametrize("question", ["aapl quote", "Apple close", "Price of Apple"])
async def test_model_can_identify_shorthand_for_a_verified_listing(provider, question):
    assert not quotes.quote_request(question)
    answer = await quotes.quote_idea(question, [APPLE], proposed=True)
    assert answer.mode == "market" and "142.25" in answer.explanation


@pytest.mark.parametrize(("question", "subject"), [
    ("What’s the most recent closing price you have for Apple?", "Apple"),
    ("Where did Apple shares finish the last trading session?", "Apple"),
    ("What was AAPL’s last regular-session closing price in USD?", "AAPL"),
    ("How much was one share of Apple worth at market close?", "Apple"),
    ("Where did shares of Apple Inc. close?", "Apple Inc."),
])
async def test_exact_mention_keeps_conversational_words_out_of_issuer(provider, question, subject):
    answer = await quotes.quote_idea(question, [APPLE], proposed=True, subject=subject)
    assert answer.question == question and answer.mode == "market"
    assert "US$142.25" in answer.explanation
    provider[1].assert_awaited_once()


@pytest.mark.parametrize("subject", ["Twin Holdings", "DUAL.B", "Twin Holdings (DUAL.B)"])
async def test_name_and_ticker_identify_one_specific_listing(provider, subject):
    company = APPLE.model_copy(update={"ticker": "DUAL-B", "name": "Twin Holdings Inc", "cik": "1"})
    provider[0].return_value = {"listed_symbols": ["DUAL-A", "DUAL-B"], "exchange": "NYSE", "cik": "1"}
    provider[1].return_value["Meta Data"]["2. Symbol"] = "DUAL-B"
    question = "What was the closing price of Twin Holdings (DUAL.B) on the New York Stock Exchange?"
    answer = await quotes.quote_idea(question, [company], proposed=True, subject=subject)
    assert answer.question == question and "DUAL-B closed" in answer.explanation
    assert provider[1].await_args.kwargs["symbol"] == "DUAL-B"


@pytest.mark.parametrize(("question", "subject"), [
    ("What was Apple's closing price on Nasdaq?", "Apple"),
    ("Where did Apple shares close at the end of the last trading day?", "Apple"),
    ("What was AAPL worth at the end of the regular trading session?", "AAPL"),
    ("What did Apple Inc. (AAPL) close at on the NASDAQ?", "Apple Inc."),
])
async def test_verified_venue_and_regular_session_are_compatible_with_a_daily_close(provider, question, subject):
    answer = await quotes.quote_idea(question, [APPLE], proposed=True, subject=subject)
    assert answer.question == question and "US$142.25" in answer.explanation


@pytest.mark.parametrize(("question", "subject"), [
    ("What was Apple’s last closing price on NYSE?", "Apple"),
    ("What was Apple’s closing price on Nasdaq and NYSE?", "Apple"),
    ("What was AAPL's close on the London Stock Exchange?", "AAPL"),
    ("What was Apple's price at the end of last month?", "Apple"),
    ("Where did Apple close at the end of extended trading?", "Apple"),
    ("Apple (MSFT) last close?", "Apple"),
    ("Microsoft (AAPL) last close?", "AAPL"),
    ("COST (AAPL) last close?", "AAPL"),
    ("Apple (AAPL), A last close?", "Apple"),
    ("Apple (AAPL), ON last close?", "Apple"),
    ("Apple (AAPL) vs X share price?", "AAPL"),
    ("Apple (AAPL) COST closing price?", "Apple"),
    ("Apple (AAPL) price on NYSE American?", "Apple"),
    ("Apple (AAPL) price on Nasdaq (after hours)?", "AAPL"),
    ("Apple (AAPL) price for the last day of 2024?", "AAPL"),
    ("Apple (AAPL) price in CAD?", "AAPL"),
    ("Apple (AAPL) share price?", "price"),
    ("Apple (AAPL).DE closing price?", "Apple"),
    ("Apple.DE (AAPL) closing price?", "Apple.DE"),
    ("Apple (AAPL) after-hours closing price?", "Apple"),
    ("Apple (AAPL) and Microsoft closing prices?", "AAPL"),
    ("Apple (AAPL) price on Nasdaq in euros?", "Apple (AAPL)"),
])
async def test_listing_and_session_details_must_agree_before_fetching_a_price(provider, question, subject):
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea(question, [APPLE], proposed=True, subject=subject)
    provider[1].assert_not_awaited()


async def test_parenthetical_class_cannot_override_the_selected_ticker(provider):
    company = APPLE.model_copy(update={"ticker": "DUAL-B", "name": "Twin Holdings Inc", "cik": "1"})
    provider[0].return_value = {"listed_symbols": ["DUAL-A", "DUAL-B"], "exchange": "NYSE", "cik": "1"}
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea("What was Twin Holdings (DUAL.A) worth at market close?",
                                [company], proposed=True, subject="Twin Holdings")
    provider[1].assert_not_awaited()


@pytest.mark.parametrize(("question", "subject"), [
    ("What was the last close for Apple in 2023?", "Apple"),
    ("Where did Apple finish trading yesterday?", "Apple"),
    ("What was Apple’s last after-hours price?", "Apple"),
    ("What's Apple's latest share price in pounds?", "Apple"),
    ("What was Apple’s closing price in €?", "Apple"),
    ("What’s the closing price of Apple and Apple Hospitality?", "Apple"),
    ("What was the price of Apple's bonds?", "Apple"),
    ("What’s Apple’s share price in Germany?", "Apple"),
    ("What did Apple.DE close at?", "Apple.DE"),
    ("What did Apple.CO close at?", "Apple.CO"),
    ("What did Apple.CO. close at?", "Apple.CO."),
    ("What was Apple.DE Inc stock price?", "Apple.DE Inc"),
    ("What was Apple.CO Inc stock price?", "Apple.CO Inc"),
    ("AAPL - A price", "AAPL"),
    ("Apple, A last closing price", "Apple"),
    ("What did Apple close at?", "AAPL"),
    ("What did PineApple close at?", "Apple"),
    ("What did AAPL-A close at?", "AAPL"),
    ("What did MSFT close at?", "MSFT"),
    ("How much is Apple worth?", "Apple"),
    ("Apple", "Apple"),
])
async def test_mention_cannot_hide_an_unsupported_request(provider, question, subject):
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea(question, [APPLE], proposed=True, subject=subject)
    for lookup in provider:
        lookup.assert_not_awaited()


@pytest.mark.parametrize(("question", "mention", "ticker"), [
    ("What is the stock price on the market?", "on", "ON"),
    ("What is the price of a share in USD?", "USD", "USD"),
    ("How much can a share cost at market close?", "can", "CAN"),
    ("What was Example.DE Inc stock price?", "Example.DE Inc", "EX"),
    ("What was Example.CO Inc stock price?", "Example.CO Inc", "EX"),
])
@pytest.mark.parametrize("structured", [False, True])
async def test_grammatical_and_currency_words_are_not_listings(provider, question, mention, ticker, structured):
    company = APPLE.model_copy(update={"ticker": ticker, "name": "Example Inc."})
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea(question, [company], proposed=True, subject=mention if structured else None)
    provider[0].assert_not_awaited()


@pytest.mark.parametrize("ticker", ["ON", "FAST", "COST"])
async def test_explicit_word_tickers_still_work(provider, ticker):
    company = APPLE.model_copy(update={"ticker": ticker, "name": "Example Inc."})
    provider[0].return_value["listed_symbols"] = [ticker]
    provider[1].return_value["Meta Data"]["2. Symbol"] = ticker
    answer = await quotes.quote_idea(f"{ticker} last close", [company], proposed=True, subject=ticker)
    assert answer.title.startswith(ticker)


async def test_mention_must_identify_an_explicit_share_class(provider):
    company = APPLE.model_copy(update={"ticker": "DUAL-A", "name": "Twin Holdings Inc", "cik": "1"})
    provider[0].return_value = {"listed_symbols": ["DUAL-A", "DUAL-B"], "exchange": "NYSE", "cik": "1"}
    provider[1].return_value["Meta Data"]["2. Symbol"] = "DUAL-A"
    with pytest.raises(FigureUnavailable, match="which listing"):
        await quotes.quote_idea("Twin Holdings last close?", [company], proposed=True, subject="Twin Holdings")
    provider[1].assert_not_awaited()
    answer = await quotes.quote_idea("DUAL.A last close?", [company], proposed=True, subject="DUAL.A")
    assert answer.title.startswith("DUAL-A")


@pytest.mark.parametrize("question", [
    "Apple", "What is Apple?", "Why did Apple’s share price fall today?", "Apple price in 2024",
    "Microsoft close", "iPhone price", "Apple after-hours quote", "Apple and Tesla price",
])
async def test_proposed_quote_cannot_invent_or_change_the_request(provider, question):
    with pytest.raises(FigureUnavailable):
        await quotes.quote_idea(question, [APPLE], proposed=True)
    for lookup in provider:
        lookup.assert_not_awaited()


async def test_close_is_unadjusted_dated_and_not_an_intraday_quote(provider):
    answer = await quotes.quote_idea(QUESTION, [APPLE])
    assert answer.mode == "market" and answer.checked_on == "2025-05-05"
    assert "$142.25" in answer.explanation and "05 May 2025" in answer.explanation
    assert "not a live" in answer.counterpoint
    assert answer.sources[0].url == "https://www.alphavantage.co/documentation/#dailyadj"
    assert provider[1].await_args.kwargs["symbol"] == "AAPL"
    quote = await research_valuation.fetch_research_quote("AAPL", date(2025, 5, 5))
    assert not quote["split_basis_verified"]


async def test_article_is_not_a_ticker_and_exchange_is_not_a_legal_suffix(provider):
    for question, company in [
        ("What is the price of a share?", APPLE.model_copy(update={"ticker": "A", "name": "Example"})),
        ("Apple.DE share price", APPLE),
    ]:
        with pytest.raises(FigureUnavailable):
            await quotes.quote_idea(question, [company])
    provider[0].assert_not_awaited()


async def test_before_close_skips_partial_session_and_rejects_today(provider):
    quotes.datetime.hour_utc = 17
    answer = await quotes.quote_idea("What is AAPL trading at?", [APPLE])
    assert "$141.01" in answer.explanation and "02 May 2025" in answer.explanation
    with pytest.raises(FigureUnavailable, match="today"):
        await quotes.quote_idea("What's AAPL's closing price today?", [APPLE])


async def test_partial_bar_and_delayed_publication_never_become_todays_cached_close(provider):
    lookup = provider[1]
    quotes.datetime.hour_utc = 19  # 15:00 EDT
    answer = await quotes.quote_idea(QUESTION, [APPLE])
    assert "US$141.01" in answer.explanation

    quotes.datetime.hour_utc = 20  # 16:00 EDT, but the provider is still a day behind.
    lookup.return_value = {
        "Meta Data": {"2. Symbol": "AAPL"},
        "Time Series (Daily)": {"2025-05-02": {"4. close": "141.01"}},
    }
    today = "What's AAPL's closing price today?"
    with pytest.raises(FigureUnavailable, match="today"):
        await quotes.quote_idea(today, [APPLE])

    lookup.return_value = {
        "Meta Data": {"2. Symbol": "AAPL"},
        "Time Series (Daily)": {"2025-05-05": {"4. close": "155.12"}},
    }
    for _ in range(2):
        answer = await quotes.quote_idea(today, [APPLE])
        assert "US$155.12" in answer.explanation
    assert lookup.await_count == 3
    assert lookup.await_args.kwargs == {"symbol": "AAPL", "outputsize": "compact"}


@pytest.mark.parametrize(("symbol", "day", "close"), [
    ("MSFT", "2025-05-05", "142"), ("AAPL", "2025-05-10", "142"), ("AAPL", "2025-05-04", "142"),
    ("AAPL", "2025-04-30", "142"), ("AAPL", "2025-05-05", "NaN"), ("AAPL", "2025-05-05", "0"),
])
async def test_wrong_listing_stale_invalid_or_future_price_is_not_shown(provider, symbol, day, close):
    payload = provider[1].return_value
    payload["Meta Data"]["2. Symbol"] = symbol
    payload["Time Series (Daily)"] = {day: {"4. close": close}}
    with pytest.raises(FigureUnavailable, match="We couldn’t verify"):
        await quotes.quote_idea(QUESTION, [APPLE])


async def test_provider_failure_exposes_no_private_error_details(provider):
    provider[0].side_effect = TimeoutError("private error")
    with pytest.raises(FigureUnavailable, match="We couldn’t") as caught:
        await quotes.quote_idea(QUESTION, [APPLE])
    assert "private" not in str(caught.value)

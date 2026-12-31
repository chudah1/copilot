"""A proposed quote must match the trading session the user actually asked for."""
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.services import idea_quotes
from app.services import idea_research as research
from tests.eval.research_evidence import fixed_evidence


@pytest.fixture
def quote(monkeypatch):
    with fixed_evidence():
        monkeypatch.setattr(settings, "openai_api_key", "test")
        proposal = research._Envelope.model_validate({
            "intent": {"kind": "quote", "metric": None},
            "idea": {"period": None, "companies": [
                {"ticker": "FAST", "name": "Fastenal Co", "subject": "Fastenal"},
            ]},
        })
        monkeypatch.setattr(research, "_openai", AsyncMock(return_value=proposal))
        yield research.explore_idea


@pytest.mark.parametrize("question", [
    "Where did Fastenal close in the most recently completed US trading session?",
    "What was Fastenal’s closing price in the most recently completed regular US trading session?",
    "Where did Fastenal shares finish the latest regular US trading day?",
    "Where did Fastenal shares finish the last trading day, before after-hours trading?",
    "What was Fastenal worth at the end of the last US trading session, before extended hours?",
])
async def test_completed_session_is_a_request_for_the_regular_close(quote, question):
    result = await quote(question)
    assert result.mode == "market"
    assert result.explanation == "FAST closed at US$35.50 per share on 20 Jun 2025."


@pytest.mark.parametrize("question", [
    "Fastenal session?",
    "Fastenal’s price before after-hours trading?",
    "What was Fastenal's last after-hours closing price?",
    "Where did Fastenal close the last trading day before yesterday?",
    "What was Fastenal worth at the end of the last trading week?",
    "Show Fastenal's last closing price and after-hours price",
    "What was Fastenal's price one hour before the end of the trading session?",
    "Where did Fastenal close in the most recently completed regular US trading session in 2021?",
    "What was Fastenal's closing price before after-hours trading on the NYSE?",
    "What was Fastenal's last regular US trading session closing price in CAD?",
    "What was Fastenal's last closing price on Nasdaq and the NYSE?",
    "What was Fastenal's last closing price in the pre-market session?",
    "Where did Fastenal and Axon finish the latest regular US trading day?",
    "What was Fastenal's share price at the start of the last US trading day?",
    "Where did Fastenal shares close in the previous trading session after hours?",
    "What was Fastenal’s closing price at the end of the last trading day of the month?",
    "What did Fastenal close at last trading day vs the previous one?",
])
async def test_qualifiers_cannot_be_erased_by_a_regular_session_match(quote, question):
    with pytest.raises(research.UnsupportedIdea):
        await quote(question)


async def test_session_does_not_choose_a_share_class(monkeypatch):
    with fixed_evidence():
        monkeypatch.setattr(settings, "openai_api_key", "test")
        proposal = research._Envelope.model_validate({
            "intent": {"kind": "quote", "metric": None},
            "idea": {"period": None, "companies": [
                {"ticker": "BLUE-B", "name": "Blue Sky Inc.", "subject": "Blue Sky"},
            ]},
        })
        monkeypatch.setattr(research, "_openai", AsyncMock(return_value=proposal))
        with pytest.raises(research.UnsupportedIdea, match="which listing"):
            await research.explore_idea("Where did Blue Sky shares finish the last US trading day?")


@pytest.mark.parametrize("search", [True, False])
@pytest.mark.parametrize("intent", ["event", "quote"])
async def test_event_word_inside_a_verified_name_does_not_hide_a_listing_choice(monkeypatch, search, intent):
    with fixed_evidence():
        monkeypatch.setattr(settings, "openai_api_key", "test")
        monkeypatch.setattr(settings, "research_web_search_enabled", search)
        monkeypatch.setattr(research, "get_sec_issuer", AsyncMock(return_value=("BN-A", "123", "Beacon News Corp")))
        monkeypatch.setattr(idea_quotes, "get_company_profile", AsyncMock(return_value={
            "cik": "123", "listed_symbols": ["BN-A", "BN-B"], "exchange": "Nasdaq",
        }))
        proposal = research._Envelope.model_validate({
            "intent": {"kind": intent, "metric": None},
            "idea": {"period": None, "companies": [
                {"ticker": "BN-A", "name": "Beacon News Corp", "subject": "Beacon News Corp"},
            ]},
        })
        monkeypatch.setattr(research, "_openai", AsyncMock(return_value=proposal))
        with pytest.raises(research.UnsupportedIdea, match="which listing"):
            await research.explore_idea("What was Beacon News Corp’s latest closing share price?")


@pytest.mark.parametrize("question", [
    "What's the latest news for RPT's share price?",
    "What is the latest news on Morning News Corp’s closing price?",
    "What happened to Morning News Corp’s share price today?",
])
async def test_event_outside_the_name_still_requires_search(monkeypatch, question):
    with fixed_evidence():
        monkeypatch.setattr(settings, "openai_api_key", "test")
        monkeypatch.setattr(settings, "research_web_search_enabled", False)
        name, subject = ("News Corp", "RPT") if "RPT" in question else ("Morning News Corp", "Morning News Corp")
        monkeypatch.setattr(research, "get_sec_issuer", AsyncMock(return_value=("RPT", "123", name)))
        proposal = research._Envelope.model_validate({
            "intent": {"kind": "quote", "metric": None},
            "idea": {"period": None, "companies": [
                {"ticker": "RPT", "name": name, "subject": subject},
            ]},
        })
        monkeypatch.setattr(research, "_openai", AsyncMock(return_value=proposal))
        with pytest.raises(research.UnsupportedIdea, match="current sources"):
            await research.explore_idea(question)

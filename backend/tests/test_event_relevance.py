"""The same verified company must connect the question, summary and citations."""
from unittest.mock import AsyncMock

import pytest

from app.schemas.research_idea import ResearchSource
from app.services import idea_research as research
from app.services.research_search import SearchResult
from tests.test_idea_research import isolated, model, draft, _reply, _URL, _EARNINGS


@pytest.mark.parametrize("question", [_EARNINGS, "What happened to $AAPL?", "What happened to apple?"])
async def test_wrong_company_cards_never_reach_search(client, monkeypatch, model, question):
    search = AsyncMock()
    monkeypatch.setattr(research, "search_news", search)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422
    search.assert_not_awaited()


@pytest.mark.parametrize(("summary", "title", "status"), [
    ("Netflix reported stronger demand.", "Apple earnings release", 422),
    ("Apple reported stronger demand.", "Netflix earnings release", 422),
    ("Pineapple sales increased.", "AAPL results", 422),
    ("Apple reported stronger demand.", "AAPL results", 200),
])
async def test_event_must_match_summary_and_source(client, monkeypatch, model, summary, title, status):
    model[2].content = _reply({"period": None, "companies": [
        {"ticker": "AAPL", "name": "Apple Inc", "subject": "Apple"},
    ]}, "event")
    search = AsyncMock(return_value=SearchResult(summary, [
        ResearchSource(title=title, url="https://example.org/releases")
    ], 1, 0, 0))
    monkeypatch.setattr(research, "search_news", search)
    response = await client.post(_URL, json={"question": _EARNINGS})
    assert response.status_code == status, response.text
    assert bool(response.json().get("receipt")) == (status == 200)
    search.assert_awaited_once()


@pytest.mark.parametrize(("question", "text", "title"), [
    (_EARNINGS, "Netflix sales rose 20%.", "Netflix earnings"),
    ("What happened to Apple's antitrust lawsuit?", "Apple unveiled the new phone.", "Apple product launch"),
    ("What happened in the nuclear industry?", "Apple unveiled the new phone.", "Apple product launch"),
])
async def test_wrong_subject_cannot_trigger_a_retry_or_receipt(client, monkeypatch, model, question, text, title):
    model[2].content = _reply({"companies": [{"ticker": "AAPL", "name": "Apple Inc"}]}, "event")
    search = AsyncMock(return_value=SearchResult(text, [
        ResearchSource(title=title, url="https://example.org/news")
    ], 1, 0, 0))
    monkeypatch.setattr(research, "search_news", search)
    response = await client.post(_URL, json={"question": question})
    assert response.status_code == 422, response.text
    search.assert_awaited_once()


async def test_short_ticker_cannot_match_an_ordinary_word(client, monkeypatch, model, isolated):
    isolated.return_value["4"] = {"ticker": "ALL", "cik_str": 40, "title": "Allstate Corp"}
    model[2].content = _reply({"companies": [{"ticker": "ALL", "name": "Allstate", "subject": "ALL"}],
                               "period": None}, "event")
    search = AsyncMock(return_value=SearchResult("Almost all shares rose.", [
        ResearchSource(title="Markets across all sectors", url="https://example.org/releases")
    ], 1, 0, 0))
    monkeypatch.setattr(research, "search_news", search)
    response = await client.post(_URL, json={"question": "What happened to ALL?"})
    assert response.status_code == 422
    search.assert_awaited_once()

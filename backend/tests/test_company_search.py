import asyncio
from unittest.mock import AsyncMock

import pytest

from app.services import company_search, edgar
from app.services.listing_search import ListingSearchUnavailable


@pytest.fixture
def directory(monkeypatch):
    rows = [
        ("QTR", 1, "The Quartermaster Corporation"),
        ("QTRZ", 2, "Quartermaster Logistics Inc."),
        ("XION", 3, "O'Riley & Sons, Inc."),
        ("CAB", 4, "Cubby Warehouse Ltd."),
        ("BLUE-A", 5, "Blue Sky Corp."), ("BLUE-B", 5, "Blue Sky Corp."),
        ("GLOB-L", 6, "Global Group Inc."),
        ("FLAG", 7, "Square Holdings"), ("SQR", 8, "Flag Ltd."),
        ("DE", 9, "Field Equipment Inc."),
        ("TUVX", 10, "Granite Gold Fund Inc."), ("WRNG", 11, "ABCP Corporation"),
    ]
    sec = AsyncMock(return_value={
        str(i): {"ticker": ticker, "title": name, "cik_str": cik} for i, (ticker, cik, name) in enumerate(rows)
    })
    monkeypatch.setattr(edgar, "_request_json", sec)
    monkeypatch.setattr(edgar, "_ticker_cik_cache", None)
    monkeypatch.setattr(edgar, "_ticker_directory_expires", 0)
    monkeypatch.setattr(edgar, "_ticker_retry_after", 0)
    monkeypatch.setattr(edgar, "_ticker_names", {})
    monkeypatch.setattr(edgar, "_word_owners", {})
    monkeypatch.setattr(edgar, "_current_name_owners", {})
    monkeypatch.setattr(company_search, "search_listings", AsyncMock(return_value=[]))
    return sec


async def lookup(client, query):
    response = await client.post("/api/research/search", json={"query": query})
    assert response.status_code == 200, response.text
    return response.json()


async def test_exact_ticker_name_and_distinctive_word_share_one_directory(client, directory):
    for term, ticker in [
        (" qtr ", "QTR"), ("Quartermaster", "QTR"), ("The Quartermaster Corp", "QTR"),
        ("O’Riley and Sons", "XION"), ("cubby", "CAB"), ("DE", "DE"), ("blue.b", "BLUE-B"),
    ]:
        result = await lookup(client, term)
        assert result["exact_ticker"] == ticker, term
        assert result["matches"][0]["ticker"] == ticker
    directory.assert_awaited_once_with(edgar.TICKERS_URL)
    company_search.search_listings.assert_not_called()


async def test_prefix_and_symbol_name_collisions_require_selection(client, directory):
    for term, symbols in [
        ("Quartermas", ["QTR", "QTRZ"]), ("Cub", ["CAB"]),
        ("Blue Sky", ["BLUE-A", "BLUE-B"]), ("FLAG", ["FLAG", "SQR"]),
    ]:
        result = await lookup(client, term)
        assert result["exact_ticker"] is None
        assert [m["ticker"] for m in result["matches"]] == symbols
    assert [c.args[0] for c in company_search.search_listings.await_args_list] == ["Quartermas", "Cub"]


async def test_exact_provider_symbol_beats_weak_matches_and_offline_still_shows_choices(client, directory):
    for term in ("TUV", "GOLD"):
        listing = {"ticker": term, "name": "Another Listing", "exchange": "NYQ"}
        company_search.search_listings.return_value = [listing, {**listing, "ticker": "TUVX"}]
        result = await lookup(client, term)
        assert result["exact_ticker"] == term
        assert result["matches"] == [listing, {**listing, "ticker": "TUVX", "name": "Granite Gold Fund Inc."}]
    company_search.search_listings.side_effect = ListingSearchUnavailable()
    result = await lookup(client, "gold")
    assert result["exact_ticker"] is None
    assert result["matches"][0]["ticker"] == "TUVX"


async def test_hyphenated_listing_is_not_a_punctuation_stripped_company_name(client, directory):
    assert (await lookup(client, "ABC-P"))["matches"] == []
    company_search.search_listings.assert_awaited_once_with("ABC-P")


async def test_aborted_search_leaves_a_single_refresh_for_subsequent_requests(directory):
    started, release = asyncio.Event(), asyncio.Event()

    async def download(url):
        started.set()
        await release.wait()
        return directory.return_value

    directory.side_effect = download
    searches = [asyncio.create_task(edgar.sec_listing_directory()) for _ in range(2)]
    try:
        await asyncio.wait_for(started.wait(), 1)
        for search in searches:
            search.cancel()
        await asyncio.gather(*searches, return_exceptions=True)
    finally:
        release.set()
    assert (await company_search.search_companies("cubby")).exact_ticker == "CAB"
    directory.assert_awaited_once_with(edgar.TICKERS_URL)


async def test_foreign_listing_is_not_a_us_share_class(client, directory):
    foreign = {"ticker": "GLOB.L", "name": "Global UK", "exchange": "LSE"}
    company_search.search_listings.return_value = [foreign]
    assert await lookup(client, "glob.l") == {"matches": [foreign], "exact_ticker": "GLOB.L"}
    company_search.search_listings.assert_awaited_once_with("glob.l")


async def test_provider_brand_suggestion_cannot_rename_or_auto_open_an_issuer(client, directory):
    company_search.search_listings.return_value = [
        {"ticker": "CAB", "name": "Unverified Brand Inc.", "exchange": "NMS"},
    ]
    assert await lookup(client, "Unverified Brand") == {
        "matches": [{"ticker": "CAB", "name": "Cubby Warehouse Ltd.", "exchange": "NMS"}],
        "exact_ticker": None,
    }


async def test_brand_search_offers_other_listings_of_the_same_issuer_only(client, directory):
    company_search.search_listings.return_value = [
        {"ticker": "BLUE-B", "name": "Blue Sky", "exchange": "NMS"},
        {"ticker": "XYZ", "name": "Cloud Brand Fund", "exchange": "NYQ"},
    ]
    result = await lookup(client, "Cloud Brand")
    assert result["exact_ticker"] is None
    assert [row["ticker"] for row in result["matches"]] == ["BLUE-B", "BLUE-A", "XYZ"]


async def test_directory_refresh_replaces_the_search_index(client, directory, monkeypatch):
    assert (await lookup(client, "cubby"))["exact_ticker"] == "CAB"
    directory.return_value = {"0": {"ticker": "CAB", "title": "Different Inc.", "cik_str": 98}}
    monkeypatch.setattr(edgar, "_ticker_directory_expires", 0)
    assert (await lookup(client, "cubby"))["matches"] == []
    assert (await lookup(client, "different"))["exact_ticker"] == "CAB"
    assert directory.await_count == 2


async def test_fallback_and_outage_are_distinct_from_an_empty_result(client, directory):
    assert (await lookup(client, "Unknown Enterprise"))["matches"] == []
    company_search.search_listings.side_effect = ListingSearchUnavailable()
    assert (await client.post("/api/research/search", json={"query": "Unknown Enterprise"})).status_code == 503
    assert (await lookup(client, "QTR"))["exact_ticker"] == "QTR"
    edgar._ticker_directory_expires = 0
    directory.side_effect = TimeoutError()
    assert (await client.post("/api/research/search", json={"query": "QTR"})).status_code == 503
    company_search.search_listings.side_effect = None
    company_search.search_listings.return_value = [{"ticker": "QTR", "name": "New Listing", "exchange": "NYQ"}]
    assert (await lookup(client, "QTR"))["matches"][0]["name"] == "New Listing"


async def test_invalid_input_never_reaches_providers(client, directory):
    for term in ("   ", "x" * 101):
        assert (await client.post("/api/research/search", json={"query": term})).status_code == 422
    for term in ("What's changed?", "$$$"):
        assert (await lookup(client, term))["matches"] == []
    directory.assert_not_called()
    company_search.search_listings.assert_not_called()


async def test_private_autocomplete_never_sends_question_fragments_to_the_provider(client, directory):
    for term, ticker in [("Cubby Warehouse", "CAB"), ("Which fund owns", None)]:
        response = await client.post("/api/research/search", json={"query": term, "directory_only": True})
        assert response.status_code == 200 and response.json()["exact_ticker"] == ticker
    edgar._ticker_directory_expires = 0
    directory.side_effect = TimeoutError()
    response = await client.post("/api/research/search", json={"query": "Private idea", "directory_only": True})
    assert response.status_code == 503
    company_search.search_listings.assert_not_called()

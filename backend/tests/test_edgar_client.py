import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services import edgar


def _empty_submissions() -> dict:
    return {
        "filings": {
            "recent": {
                "form": [],
                "filingDate": [],
                "accessionNumber": [],
                "primaryDocument": [],
                "items": [],
            }
        }
    }


@pytest.fixture(autouse=True)
def clear_edgar_caches(monkeypatch):
    monkeypatch.setattr(edgar, "_ticker_cik_cache", None)
    monkeypatch.setattr(edgar, "_ticker_retry_after", 0.0)
    monkeypatch.setattr(edgar, "_name_index", None)
    monkeypatch.setattr(edgar, "_document_cache", {})
    monkeypatch.setattr(edgar, "_document_inflight", {})
    edgar._submissions_cache.clear()
    edgar._submissions_inflight.clear()
    edgar._company_facts_cache.clear()
    edgar._company_facts_inflight.clear()
    yield
    edgar._submissions_cache.clear()
    edgar._submissions_inflight.clear()
    edgar._company_facts_cache.clear()
    edgar._company_facts_inflight.clear()


_DOCUMENT = "https://www.sec.gov/Archives/edgar/data/123/456/report.htm"


@pytest.fixture
def listings(monkeypatch):
    directory = {
        "0": {"ticker": "ABC", "title": "New Brand Inc", "cik_str": 123},
        "1": {"ticker": "OTHER", "title": "Other Brand Inc", "cik_str": 456},
        "2": {"ticker": "DUAL-A", "title": "Split Co", "cik_str": 789},
        "3": {"ticker": "DUAL-B", "title": "Split Co", "cik_str": 789},
    }
    monkeypatch.setattr(edgar, "_request_json", AsyncMock(return_value=directory))
    return directory


@pytest.mark.parametrize("suffix", ["Holdings, Inc.", "Group PLC"])
async def test_complete_business_name_can_omit_parent_suffix(listings, suffix):
    listings["0"]["title"] = f"North Shore {suffix}"
    issuer = await edgar.get_sec_issuer("ABC")
    assert edgar.current_issuer_name(*issuer, "North Shore")
    assert edgar.issuer_name_key("North Shore") != edgar.issuer_name_key(issuer[2])
    for subject in ("North", "Shore", "North Sh", "North Shore UK", "North Shore.DE",
                    "North Shore Inc.", "North Shore services", "North Shore adjusted"):
        assert not edgar.current_issuer_name(*issuer, subject)


@pytest.mark.parametrize("other", ["North Shore Inc.", "North Shore Group", "North Shore Logistics", "NorthShore"])
async def test_short_business_name_must_not_point_to_another_issuer(listings, monkeypatch, other):
    listings["0"]["title"] = "North Shore Holdings, Inc."
    listings["1"]["title"] = other
    issuer = await edgar.get_sec_issuer("ABC")
    assert not edgar.current_issuer_name(*issuer, "North Shore")
    listings["1"]["cik_str"] = 123
    monkeypatch.setattr(edgar, "_ticker_directory_expires", 0.0)
    issuer = await edgar.get_sec_issuer("ABC")
    assert edgar.current_issuer_name(*issuer, "North Shore")


async def test_possessive_in_short_name_keeps_the_s_and_requires_one_owner(listings, monkeypatch):
    listings["0"]["title"] = "QUINCYS BAKERY INC"
    issuer = await edgar.get_sec_issuer("ABC")
    assert edgar.current_issuer_name(*issuer, "Quincy’s")
    assert edgar.current_issuer_name(*issuer, "Quincy's")
    assert not edgar.current_issuer_name(*issuer, "Quincy")
    listings["1"]["title"] = "Quincy's Hardware Ltd."
    monkeypatch.setattr(edgar, "_ticker_directory_expires", 0.0)
    issuer = await edgar.get_sec_issuer("ABC")
    assert not edgar.current_issuer_name(*issuer, "Quincy’s")


async def test_name_index_uses_active_unique_issuers_not_similarity_or_stale_names(listings):
    data = (
        b"OLD: BRAND, INC.:0000000123:\r\nOLD: BRAND, INC.:0000000123:\n"
        b"OLD BRAND:0000987654:\nOTHER BRAND:0000000123:\nOTHER:0000000123:\n"
        b"SHARED INC:0000000123:\nSHARED CO:0000000456:\nSPLIT OLD:0000000789:\n"
        b"OLD ACQUISITION CORP:0000000123:\nBAD ROW:123:\nTRUNCATED:0000000123"
    )
    with patch.object(edgar, "_request", return_value=httpx.Response(200, content=data)) as request:
        assert await edgar.former_listing_candidates("Old Brand Corp.") == ["ABC"]
        assert await edgar.former_listing_candidates("Split Old") == ["DUAL-A", "DUAL-B"]
        for subject in ("Brand", "Other Brand", "Other", "Shared Co",
                        "Old Acquisition", "Bad row", "Truncated"):
            assert await edgar.former_listing_candidates(subject) == []
        request.assert_awaited_once_with("https://www.sec.gov/Archives/edgar/cik-lookup-data.txt", stream=True)


async def test_name_index_shared_even_when_first_reader_cancels(listings):
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch():
        started.set()
        await release.wait()
        return b"ALPHA:0000000123:\nBETA:0000000456:\n"

    with patch.object(edgar, "_fetch_name_index", side_effect=fetch) as request:
        first = asyncio.create_task(edgar.former_listing_candidates("Alpha"))
        await asyncio.wait_for(started.wait(), 1)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(edgar.former_listing_candidates("Beta"))
        release.set()
        assert await second == ["OTHER"]
        assert await edgar.former_listing_candidates("Alpha") == ["ABC"]
        request.assert_awaited_once()
        assert edgar._name_index.task is None


async def test_name_index_cools_down_after_failure_and_expires_with_directory(listings, monkeypatch):
    clock = MagicMock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr(edgar, "time", clock)
    data = b"ALPHA:0000000123:\nBETA:0000000456:\n"
    with patch.object(edgar, "_fetch_name_index", side_effect=[TimeoutError(), data, data]) as request:
        assert await edgar.former_listing_candidates("Alpha") == []
        assert await edgar.former_listing_candidates("Beta") == []
        request.assert_awaited_once()
        clock.monotonic.return_value += 61
        assert await edgar.former_listing_candidates("Alpha") == ["ABC"]
        listings["0"]["cik_str"] = 987
        clock.monotonic.return_value += 86401
        assert await edgar.former_listing_candidates("Alpha") == []
        assert await edgar.former_listing_candidates("Beta") == ["OTHER"]
        assert request.await_count == 3


async def test_name_index_refuses_oversized_download_and_closes_stream(listings, monkeypatch):
    monkeypatch.setattr(edgar, "_NAME_INDEX_MAX_BYTES", 12)
    response = httpx.Response(200, stream=httpx.ByteStream(b"ALPHA:0000000123:\n"))
    with patch.object(edgar, "_request", return_value=response):
        assert await edgar.former_listing_candidates("Alpha") == []
        assert response.is_closed


async def test_name_index_closes_retry_response_and_uses_shared_sec_request_budget(listings):
    responses = [
        httpx.Response(429, headers={"Retry-After": "0"}, stream=httpx.ByteStream(b"rate limit")),
        httpx.Response(200, stream=httpx.ByteStream(b"ALPHA:0000000123:\n")),
    ]
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: responses.pop(0)))
    first, second = responses
    with (
        patch.object(edgar, "_get_http_client", return_value=client),
        patch.object(edgar, "_wait_for_request_slot") as slot,
    ):
        async with client:
            assert await edgar.former_listing_candidates("Alpha") == ["ABC"]
        assert first.is_closed and second.is_closed
        assert slot.await_count == 2


async def test_new_directory_supersedes_pending_old_name_lookup(listings, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch():
        started.set()
        await release.wait()
        return b"ALPHA:0000000123:\nBETA:0000000456:\n"

    with patch.object(edgar, "_fetch_name_index", side_effect=fetch):
        first = asyncio.create_task(edgar.former_listing_candidates("Alpha"))
        await asyncio.wait_for(started.wait(), 1)
        listings["0"]["cik_str"] = 987
        monkeypatch.setattr(edgar, "_ticker_directory_expires", 0.0)
        await edgar.sec_listing_directory()
        release.set()
        assert await first == []
        assert await edgar.former_listing_candidates("Alpha") == []


async def test_issuer_warmup_and_first_question_share_the_directory(monkeypatch):
    monkeypatch.setattr(edgar, "_ticker_names", {})
    started, release = asyncio.Event(), asyncio.Event()

    async def download(url):
        started.set()
        await release.wait()
        return {"0": {"ticker": "AAPL", "cik_str": 123, "title": "Apple Inc."}}

    with patch.object(edgar, "_request_json", side_effect=download) as request:
        warmup = asyncio.create_task(edgar.warm_issuer_directory())
        await asyncio.wait_for(started.wait(), 1)
        lookup = asyncio.create_task(edgar.get_sec_issuer("AAPL"))
        await asyncio.sleep(0)
        release.set()
        await warmup
        assert await lookup == ("AAPL", "123", "Apple Inc.")
        request.assert_awaited_once_with(edgar.TICKERS_URL)


async def test_issuer_warmup_failure_allows_on_demand_retry(monkeypatch):
    monkeypatch.setattr(edgar, "_ticker_names", {})
    directory = {"0": {"ticker": "AAPL", "cik_str": 123, "title": "Apple Inc."}}
    with patch.object(edgar, "_request_json", side_effect=[TimeoutError(), directory]) as request:
        await edgar.warm_issuer_directory()
        assert await edgar.get_sec_issuer("AAPL") == ("AAPL", "123", "Apple Inc.")
        assert request.await_count == 2


async def test_expired_directory_does_not_return_stale_identity_or_stampede_on_failure(monkeypatch):
    clock = MagicMock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr(edgar, "time", clock)
    old = {"0": {"ticker": "ABC", "cik_str": 123, "title": "First Inc."}}
    new = {"0": {"ticker": "ABC", "cik_str": 456, "title": "Second Inc."}}
    with patch.object(edgar, "_request_json", side_effect=[old, TimeoutError(), new]) as request:
        assert await edgar.get_sec_issuer("ABC") == ("ABC", "123", "First Inc.")
        clock.monotonic.return_value += 86401
        with pytest.raises(TimeoutError):
            await edgar.get_sec_issuer("ABC")
        with pytest.raises(RuntimeError):
            await edgar.get_sec_issuer("ABC")
        assert request.await_count == 2
        clock.monotonic.return_value += 61
        assert await edgar.get_sec_issuer("ABC") == ("ABC", "456", "Second Inc.")


@pytest.mark.parametrize(("form", "file", "text", "accepted", "downloads"), [
    ("8-K12G3", "report.htm", "Oak, Inc., the predecessor issuer, converted.", True, 1),
    ("8-K12B", "report.htm", "Oak Corp was an adviser. Pine Inc, the predecessor registrant, merged.", False, 1),
    ("8-K12B", "report.htm", "Blue Oak Inc., the predecessor registrant, merged.", False, 1),
    ("8-K12B", "report.htm", "Oak, the new parent, bought the predecessor issuer.", False, 1),
    ("8-K12B", "../report.htm", "Oak Corp, the predecessor issuer, merged.", False, 0),
    ("8-K", "report.htm", "Oak Corp, the predecessor issuer, merged.", False, 0),
])
async def test_successor_requires_explicit_predecessor_in_its_own_filing(form, file, text, accepted, downloads):
    directory = {"0": {"ticker": "ABC", "cik_str": 123, "title": "Oak Holdings Inc."}}
    profile = {
        "cik": "123", "name": "Oak Holdings Inc.", "tickers": ["ABC"], "formerNames": [],
        "filings": {"recent": {"form": [form], "accessionNumber": ["0000000123-25-000001"], "primaryDocument": [file]}},
    }
    with (
        patch.object(edgar, "_request_json", return_value=directory),
        patch.object(edgar, "_get_submissions", return_value=profile),
        patch.object(edgar, "fetch_sec_text", return_value=text) as document,
    ):
        assert await edgar.verify_sec_previous_name("ABC", "123", "oakholdings", "oak") is accepted
        assert document.await_count == downloads


async def test_shared_document_fetch_survives_one_cancelled_reader_and_reuses_only_public_text():
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch(_url):
        started.set()
        await release.wait()
        return httpx.Response(200, text="Public filing")

    with patch.object(edgar, "_request", side_effect=fetch) as request:
        first = asyncio.create_task(edgar.fetch_sec_text(_DOCUMENT))
        await started.wait()
        second = asyncio.create_task(edgar.fetch_sec_text(_DOCUMENT))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        assert await second == "Public filing"
        assert await edgar.fetch_sec_text(_DOCUMENT) == "Public filing"
        request.assert_awaited_once_with(_DOCUMENT)
        assert not edgar._document_inflight


async def test_cancelled_submissions_readers_do_not_leave_a_failed_task_for_the_next_check():
    started, release = asyncio.Event(), asyncio.Event()

    async def blocked(_url):
        started.set()
        await release.wait()
        raise TimeoutError

    with patch.object(edgar, "_request_json", side_effect=blocked):
        reader = asyncio.create_task(edgar._get_submissions("123"))
        await started.wait()
        task = edgar._submissions_inflight["123"]
        reader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reader
        release.set()
        with pytest.raises(TimeoutError):
            await task
        assert not edgar._submissions_inflight
    payload = {"filings": {"recent": {"form": []}}}
    with patch.object(edgar, "_request_json", return_value=payload):
        assert await edgar._get_submissions("123") == payload


async def test_document_errors_are_not_cached_and_non_sec_urls_are_rejected():
    with patch.object(edgar, "_request", side_effect=[
        httpx.ReadTimeout("unavailable"), httpx.Response(200, text=" "), httpx.Response(200, text="ok"),
    ]) as request:
        with pytest.raises(ValueError):
            await edgar.fetch_sec_text("https://www.sec.gov.example.org/test.htm")
        with pytest.raises(httpx.ReadTimeout):
            await edgar.fetch_sec_text(_DOCUMENT)
        with pytest.raises(ValueError):
            await edgar.fetch_sec_text(_DOCUMENT)
        assert await edgar.fetch_sec_text(_DOCUMENT) == "ok"
        assert request.await_count == 3


async def test_document_cache_expires_and_evicts_old_files(monkeypatch):
    monkeypatch.setattr(edgar, "_DOCUMENT_CACHE_MAX_ENTRIES", 1)
    with patch.object(edgar, "_request", return_value=httpx.Response(200, text="ok")) as request:
        await edgar.fetch_sec_text(_DOCUMENT)
        await edgar.fetch_sec_text(_DOCUMENT + "l")
        assert len(edgar._document_cache) == 1
        await edgar.fetch_sec_text(_DOCUMENT)
        monkeypatch.setattr(edgar, "_DOCUMENT_CACHE_TTL_SECONDS", 0)
        await edgar.fetch_sec_text(_DOCUMENT)
        assert request.await_count == 4


async def test_oversized_exhibit_can_be_read_without_displacing_cached_documents(monkeypatch):
    monkeypatch.setattr(edgar, "_DOCUMENT_CACHE_MAX_BYTES", 128)
    with patch.object(edgar, "_request", side_effect=[
        httpx.Response(200, text="small"), httpx.Response(200, text="X" * 160),
    ]) as request:
        assert await edgar.fetch_sec_text(_DOCUMENT) == "small"
        assert len(await edgar.fetch_sec_text(_DOCUMENT + "l")) == 160
        assert await edgar.fetch_sec_text(_DOCUMENT) == "small"
        assert request.await_count == 2 and list(edgar._document_cache) == [_DOCUMENT]


async def test_invalid_directory_or_missing_submissions_do_not_become_permanent_empty_results():
    with patch.object(edgar, "_request_json", side_effect=[
        {}, {"0": {"ticker": "TEST", "cik_str": 123}}, {}, _empty_submissions(),
    ]):
        with pytest.raises(ValueError, match="directory"):
            await edgar.get_recent_8k_filings("TEST", diagnostics={})
        with pytest.raises(ValueError, match="filings"):
            await edgar.get_recent_8k_filings("TEST", diagnostics={})
        assert await edgar.get_recent_8k_filings("TEST", diagnostics={}) == []


@pytest.mark.parametrize("fetch", [edgar.get_recent_8k_filings, edgar.get_recent_form4_transactions])
async def test_monitoring_distinguishes_unavailable_unsupported_and_empty_sec_sources(fetch):
    with patch.object(edgar, "_load_ticker_cik_map", side_effect=[
        httpx.ReadTimeout("issuer lookup failed"), {"TEST": "123"}, {"TEST": "123"}, {"TEST": "123"},
    ]), patch.object(edgar, "_request_json", side_effect=[httpx.ReadTimeout("submissions failed"), _empty_submissions()]):
        with pytest.raises(httpx.ReadTimeout):
            await fetch("TEST", diagnostics={})
        info = {}
        assert await fetch("TEST.L", diagnostics=info) == []
        assert info == {"unsupported": True}
        with pytest.raises(httpx.ReadTimeout):
            await fetch("TEST", diagnostics={})
        info = {}
        assert await fetch("TEST", diagnostics=info) == []
        assert not info.get("unsupported") and not info.get("documents_failed")


def _form4_submissions(count):
    return {"filings": {"recent": {
        "form": ["4"] * count, "filingDate": ["2026-05-01"] * count,
        "accessionNumber": [str(i) for i in range(count)],
        "primaryDocument": ["xslF345X06/ownership.xml"] * count,
    }}}


async def test_incomplete_8k_rows_report_a_gap_without_losing_readable_filings():
    data = _form4_submissions(2)
    recent = data["filings"]["recent"]
    recent.update(form=["8-K", "8-K"], filingDate=["unknown", "2026-05-01"], items=["2.02", "8.01"])
    with (
        patch.object(edgar, "_load_ticker_cik_map", return_value={"TEST": "123"}),
        patch.object(edgar, "_get_submissions", return_value=data),
    ):
        info = {}
        rows = await edgar.get_recent_8k_filings("TEST", date(2026, 4, 29), diagnostics=info)
        assert [row.items for row in rows] == [["8.01"]]
        assert info == {"documents_checked": 1, "documents_failed": 1}
        recent["items"] = []
        with pytest.raises(ValueError, match="8-K"):
            await edgar.get_recent_8k_filings("TEST", date(2026, 4, 29), diagnostics={})


async def test_form4_partial_outage_keeps_valid_trades_and_counts_valid_empty_documents():
    trade = """<ownershipDocument>
      <isOfficer>1</isOfficer><nonDerivativeTransaction>
        <transactionCode>P</transactionCode><transactionShares><value>10</value></transactionShares>
      </nonDerivativeTransaction>
    </ownershipDocument>"""
    with (
        patch.object(edgar, "_load_ticker_cik_map", return_value={"TEST": "123"}),
        patch.object(edgar, "_get_submissions", return_value=_form4_submissions(3)),
        patch.object(edgar, "fetch_sec_text", side_effect=[trade, httpx.ReadTimeout("private"), "<ownershipDocument/>"]),
    ):
        info = {}
        rows = await edgar.get_recent_form4_transactions("TEST", date(2026, 4, 29), diagnostics=info)
        assert [row["shares"] for row in rows] == [10]
        assert info == {"documents_checked": 2, "documents_failed": 1}


@pytest.mark.parametrize("invalid", ["<broken>", "<html>Blocked</html>"])
async def test_unreadable_form4_is_not_an_empty_check_or_a_cache_hit(invalid):
    with (
        patch.object(edgar, "_load_ticker_cik_map", return_value={"TEST": "123"}),
        patch.object(edgar, "_get_submissions", return_value=_form4_submissions(1)),
        patch.object(edgar, "_request", side_effect=[
            httpx.Response(200, text=invalid), httpx.Response(200, text="<ownershipDocument/>"),
        ]),
    ):
        info = {}
        with pytest.raises(ValueError, match="Form 4"):
            await edgar.get_recent_form4_transactions("TEST", date(2026, 4, 29), diagnostics=info)
        assert info == {"documents_checked": 0, "documents_failed": 1}
        assert await edgar.get_recent_form4_transactions("TEST", date(2026, 4, 29), diagnostics={}) == []


@pytest.mark.asyncio
async def test_8k_and_form4_share_one_submissions_fetch():
    request_json = AsyncMock(return_value=_empty_submissions())

    with (
        patch("app.services.edgar.get_cik_for_ticker", new=AsyncMock(return_value="320193")),
        patch("app.services.edgar._request_json", new=request_json),
    ):
        await edgar.get_recent_8k_filings("AAPL", since=date(2026, 7, 1))
        await edgar.get_recent_form4_transactions("AAPL", since=date(2026, 7, 1))

    request_json.assert_awaited_once_with(
        "https://data.sec.gov/submissions/CIK0000320193.json"
    )


@pytest.mark.asyncio
async def test_concurrent_requests_for_same_cik_are_coalesced():
    release = asyncio.Event()

    async def slow_response(_url: str) -> dict:
        await release.wait()
        return _empty_submissions()

    request_json = AsyncMock(side_effect=slow_response)

    with (
        patch("app.services.edgar.get_cik_for_ticker", new=AsyncMock(return_value="1045810")),
        patch("app.services.edgar._request_json", new=request_json),
    ):
        first = asyncio.create_task(
            edgar.get_recent_8k_filings("NVDA", since=date(2026, 7, 1))
        )
        second = asyncio.create_task(
            edgar.get_recent_8k_filings("NVDA", since=date(2026, 7, 1))
        )
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)

    assert request_json.await_count == 1


@pytest.mark.asyncio
async def test_request_retries_429_and_honours_retry_after():
    request = httpx.Request("GET", "https://data.sec.gov/example.json")
    responses = [
        httpx.Response(429, headers={"Retry-After": "2"}, request=request),
        httpx.Response(200, json={"ok": True}, request=request),
    ]
    client = AsyncMock()
    client.get = AsyncMock(side_effect=responses)
    sleep = AsyncMock()

    with (
        patch("app.services.edgar._get_http_client", new=AsyncMock(return_value=client)),
        patch("app.services.edgar._wait_for_request_slot", new=AsyncMock()),
        patch("app.services.edgar.asyncio.sleep", new=sleep),
    ):
        result = await edgar._request_json("https://data.sec.gov/example.json")

    assert result == {"ok": True}
    assert client.get.await_count == 2
    sleep.assert_awaited_once_with(2.0)


@pytest.mark.asyncio
async def test_request_does_not_retry_non_transient_4xx():
    request = httpx.Request("GET", "https://data.sec.gov/missing.json")
    client = AsyncMock()
    client.get = AsyncMock(
        return_value=httpx.Response(404, request=request)
    )

    with (
        patch("app.services.edgar._get_http_client", new=AsyncMock(return_value=client)),
        patch("app.services.edgar._wait_for_request_slot", new=AsyncMock()),
    ):
        with pytest.raises(httpx.HTTPStatusError):
            await edgar._request_json("https://data.sec.gov/missing.json")

    client.get.assert_awaited_once()


async def test_company_facts_coalesce_same_issuer_and_cache_by_cik():
    data = {"entityName": "Alphabet Inc.", "facts": {}}
    lookup = AsyncMock(return_value={"GOOG": "1652044", "GOOGL": "1652044"})
    request = AsyncMock(return_value=data)
    with patch.object(edgar, "_load_ticker_cik_map", lookup), patch.object(edgar, "_request_json", request):
        first, second = await asyncio.gather(edgar.get_company_facts("GOOG"), edgar.get_company_facts("GOOGL"))
        assert first == second == ("1652044", data)
        assert await edgar.get_company_facts("GOOG") == first
        assert await edgar.get_company_facts("GOOGL.L") is None
    request.assert_awaited_once_with("https://data.sec.gov/api/xbrl/companyfacts/CIK0001652044.json")


@pytest.mark.parametrize("ticker", ["BRK.B", "brk.b_us_eq", "BRK-B"])
async def test_share_class_resolves_consistently_for_monitoring_and_research(ticker):
    submissions = {"tickers": ["BRK-A", "BRK-B"], "exchanges": ["Other", "NYSE"]}
    facts = {"facts": {}}
    with (
        patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value={"BRK-B": "1067983"})),
        patch.object(edgar, "_request_json", AsyncMock(return_value=facts)),
        patch.object(edgar, "_get_submissions", AsyncMock(return_value=submissions)),
    ):
        assert await edgar.get_cik_for_ticker(ticker) == "1067983"
        assert await edgar.get_company_facts(ticker) == ("1067983", facts)
        assert (await edgar.get_company_profile(ticker))["exchange"] == "NYSE"


@pytest.mark.parametrize("ticker", ["TEST.L", "TEST_UK_EQ", "TESTL_EQ", "TEST_ZZ_EQ"])
async def test_exchange_suffix_cannot_match_a_different_sec_security(ticker):
    mapping = {"TEST": "1", "TEST-L": "2", "TESTL": "3"}
    with (
        patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value=mapping)),
        patch.object(edgar, "_request_json", AsyncMock()) as request,
        patch.object(edgar, "_get_submissions", AsyncMock()) as submissions,
    ):
        assert await edgar.get_cik_for_ticker(ticker) is None
        assert await edgar.get_company_facts(ticker) is None
        assert await edgar.get_company_profile(ticker) is None
    request.assert_not_awaited()
    submissions.assert_not_awaited()


async def test_exact_sec_symbol_wins_before_alias_lookup():
    mapping = {"BRK.B": "1", "BRK-B": "2"}
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value=mapping)):
        assert await edgar.get_cik_for_ticker(" brk.b ") == "1"


async def test_dotted_class_requires_matching_listed_pair_and_never_overrides_exact_ticker(monkeypatch):
    mapping = {"TST-A": "1", "TST-B": "1", "TST-L": "1", "DIFF-A": "1", "DIFF-B": "2", "SOLO-A": "3"}
    monkeypatch.setattr(edgar, "_ticker_names", {"TST-B": "Test Inc", "TST.B": "Different Inc"})
    with patch.object(edgar, "_load_ticker_cik_map", return_value=mapping):
        assert await edgar.get_sec_issuer("TST.B") == ("TST-B", "1", "Test Inc")
        for ticker in ["TST.L", "DIFF.A", "SOLO.A", "TST-A_US_EQ"]:
            assert await edgar.get_sec_issuer(ticker) is None
        mapping["TST.B"] = "2"
        assert await edgar.get_sec_issuer("TST.B") == ("TST.B", "2", "Different Inc")


async def test_monitoring_lookup_is_optional_but_research_exposes_outages():
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(side_effect=RuntimeError("offline"))):
        assert await edgar.get_cik_for_ticker("AAPL") is None
        with pytest.raises(RuntimeError, match="offline"):
            await edgar.get_company_facts("AAPL")
        with pytest.raises(RuntimeError, match="offline"):
            await edgar.get_company_profile("AAPL")


async def test_company_facts_failed_fetch_can_retry():
    lookup = AsyncMock(return_value={"NVDA": "1045810"})
    request = AsyncMock(side_effect=[RuntimeError("offline"), {"facts": {}}])
    with patch.object(edgar, "_load_ticker_cik_map", lookup), patch.object(edgar, "_request_json", request):
        with pytest.raises(RuntimeError):
            await edgar.get_company_facts("NVDA")
        assert await edgar.get_company_facts("NVDA") == ("1045810", {"facts": {}})
    assert request.await_count == 2


async def test_mismatched_sec_responses_are_never_returned_or_cached_as_that_company():
    with (
        patch.object(edgar, "_load_ticker_cik_map", return_value={"TST": "123"}),
        patch.object(edgar, "_request_json", side_effect=[{"cik": 456}, {"cik": "0000000123"}]),
        patch.object(edgar, "_get_submissions", return_value={"cik": "456", "tickers": ["TST"]}),
    ):
        with pytest.raises(ValueError):
            await edgar.get_company_facts("TST")
        assert await edgar.get_company_facts("TST") == ("123", {"cik": "0000000123"})
        with pytest.raises(ValueError):
            await edgar.get_company_profile("TST")


async def test_profile_uses_submissions_metadata_for_exact_symbol():
    payload = {"name": "Example Bank", "sicDescription": "National Commercial Banks", "tickers": ["TEST", "TEST-P"], "exchanges": ["NYSE", "Nasdaq"], "fiscalYearEnd": "1231"}
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value={"TEST": "1"})), patch.object(edgar, "_get_submissions", AsyncMock(return_value=payload)) as load:
        result = await edgar.get_company_profile("TEST")
        assert result["industry"] == "National Commercial Banks"
        assert result["exchange"] == "NYSE"
        assert await edgar.get_company_profile("TEST.L") is None
        load.assert_awaited_once_with("1")

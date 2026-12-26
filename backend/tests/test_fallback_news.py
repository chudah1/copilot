from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.services import news_collector as news
from app.services import monitoring_sources
from app.services.coverage import CoveragePassBuilder


OIL = {
    "entity_type": "commodity", "metric": "wti_crude_oil_price", "signal_type": "macro_series_change",
    "label": "WTI crude oil price trend", "claim_text": "private reason", "rationale": "private rationale",
    "signal_id": "signal-1", "claim_id": "claim-1",
}


def _article(title, age=1, url="https://example.org/article"):
    return {
        "title": title, "link": url, "publisher": "Energy Journal",
        "providerPublishTime": int((datetime.now(timezone.utc) - timedelta(days=age)).timestamp()),
    }


async def test_wti_coverage_without_mentioning_iau(monkeypatch):
    search = AsyncMock(return_value=[_article("WTI crude oil drops on higher inventories")])
    monkeypatch.setattr(news, "_search_news", search)
    diagnostics = {}
    rows = await news.collect_fallback_news(
        "IAU", "iShares Gold Trust", [OIL, OIL], include_company=False, days_back=7, diagnostics=diagnostics,
    )
    assert len(rows) == 1 and rows[0]["event_type"] == "news_or_earnings_candidate"
    evidence = rows[0]["evidence"]
    assert evidence["external_driver"] and evidence["source"] == "Energy Journal"
    assert evidence["signal_id"] == "signal-1" and evidence["claim_id"] == "claim-1"
    assert evidence["url"] == "https://example.org/article"
    assert search.call_count == 1 and "private" not in str(search.call_args)
    assert diagnostics["details"]["external"] and not diagnostics["details"]["include_company"]


async def test_company_and_driver_search_dedupe_and_keep_only_grounded_driver_matches(monkeypatch):
    search = AsyncMock(return_value=[
        _article("IAU changes course as WTI crude oil falls"),
        _article("SoFi expands in Europe", url="https://example.org/sofi"),
        _article("Brent crude hits a new high", url="https://example.org/brent"),
        _article("W&T Offshore (WTI) names new director", url="https://example.org/wt"),
        _article("WTI crude oil hits a one-year low", age=12, url="https://example.org/old"),
        _article("WTI crude oil rises", age=-1, url="https://example.org/future"),
        _article("WTI crude plunges", url="javascript:void(0)"),
        _article("WTI crude plunges", url="https://finance.yahoo.com@bad.example/article"),
        _article("WTI crude plunges", url="https://localhost/"),
        _article("WTI crude plunges", url="https://127.0.0.1/"),
        _article("Oil prices weigh on W&T Offshore (WTI) director vote", url="https://example.org/wt-oil"),
        _article("WTI crude oil market recap", url="https://example.org/recap"),
    ])
    monkeypatch.setattr(news, "_search_news", search)
    diagnostics = {}
    rows = await news.collect_fallback_news(
        "IAU", "iShares Gold Trust", [OIL, {**OIL, "signal_id": "signal-2"}],
        include_company=True, days_back=7, diagnostics=diagnostics,
    )
    assert search.await_count == 2
    assert len(rows) == 1
    assert rows[0]["evidence"]["matched_signal_ids"] == ["signal-1", "signal-2"]
    assert diagnostics["queried"] and diagnostics["details"]["status"] == "ok"


async def test_driver_failure_still_keeps_fallback_company_match(monkeypatch):
    async def lookup(query):
        if query != "SOFI":
            raise TimeoutError("private error")
        return [
            _article("SoFi reports stronger loan growth", url="https://example.org/sofi"),
            _article("ServiceNow shares drop on AI concerns"),
        ]

    monkeypatch.setattr(news, "_search_news", lookup)
    diagnostics = {}
    rows = await news.collect_fallback_news(
        "SOFI_US_EQ", "SoFi Technologies, Inc.", [OIL, {"label": "SoFi loan growth"}],
        include_company=True, days_back=7, diagnostics=diagnostics,
    )
    assert [row["evidence"]["url"] for row in rows] == ["https://example.org/sofi"]
    assert diagnostics["details"]["status"] == "partial" and diagnostics["error"]
    assert diagnostics["details"]["failed_queries"] == ["DCOILWTICO"]
    assert "private error" not in str(diagnostics)


async def test_no_eligible_driver_is_not_successful_coverage(monkeypatch):
    search = AsyncMock()
    monkeypatch.setattr(news, "_search_news", search)
    diagnostics = {}
    assert not await news.collect_fallback_news(
        "IAU", "iShares Gold Trust", [{"label": "Private note", "entity_type": "held_company"}],
        include_company=False, days_back=7, diagnostics=diagnostics,
    )
    assert not diagnostics["queried"] and not search.await_count


async def test_total_failure_is_not_reported_as_quiet(monkeypatch):
    monkeypatch.setattr(news, "_search_news", AsyncMock(side_effect=TimeoutError("private error")))
    diagnostics = {}
    assert not await news.collect_fallback_news(
        "IAU", "iShares Gold Trust", [OIL], include_company=True, days_back=7, diagnostics=diagnostics,
    )
    assert diagnostics["queried"] and diagnostics["details"]["status"] == "unavailable"
    assert diagnostics["error"] and "private error" not in str(diagnostics)


@pytest.mark.parametrize(("metric", "title"), [
    ("DCOILBRENTEU", "Brent crude drops 5% on weaker demand"),
    ("DFII10", "US 10-year real yields climb to a new high"),
    ("PCEPILFE", "US core PCE inflation cools"),
])
async def test_macro_headlines_match_only_the_named_series(monkeypatch, metric, title):
    monkeypatch.setattr(news, "_search_news", AsyncMock(return_value=[
        _article("WTI crude oil drops", url="https://example.org/wti"),
        _article(title),
    ]))
    rows = await news.collect_fallback_news(
        "IAU", "iShares Gold Trust", [{**OIL, "metric": metric, "label": metric}],
        include_company=False, days_back=7, diagnostics={},
    )
    assert [row["description"] for row in rows] == [title]


async def test_public_feed_caches_success_only(monkeypatch):
    """Exercise actual provider parsing offline, not a mocked list of pre-screened articles."""
    real_client = httpx.AsyncClient
    responses = iter([{"error": "unavailable"}, {"news": [_article("WTI crude drops")]}])

    def fetch(request):
        assert request.url.params["q"] == "WTI"
        assert request.url.params["newsQueryId"] == "news_cie_vespa"
        return httpx.Response(200, json=next(responses))

    monkeypatch.setattr(news, "_news_cache", news.TTLCache(ttl_seconds=60))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(fetch), **kw))
    with pytest.raises(ValueError):
        await news._search_news("WTI")
    assert (await news._search_news("WTI"))[0]["title"] == "WTI crude drops"
    assert (await news._search_news("WTI"))[0]["title"] == "WTI crude drops"


@pytest.mark.parametrize("gemini_available", [False, True])
async def test_external_news_does_not_require_a_company_news_failure(monkeypatch, gemini_available):
    async def primary(*args, diagnostics, **kwargs):
        diagnostics.update(queried=gemini_available, details={"status": "ok" if gemini_available else "not_configured"})
        return []

    async def search(query):
        return [_article("WTI crude oil drops on higher inventories")] if query == "WTI" else []

    monkeypatch.setattr(news, "_search_news", search)
    monkeypatch.setattr(monitoring_sources, "collect_news_evidence", primary)
    monkeypatch.setattr(monitoring_sources, "fetch_company_data", AsyncMock(return_value=None))
    monkeypatch.setattr(monitoring_sources, "collect_macro_evidence", AsyncMock(return_value=[]))
    monkeypatch.setattr(monitoring_sources, "get_recent_8k_filings", AsyncMock(return_value=[]))
    monkeypatch.setattr(monitoring_sources, "get_recent_form4_transactions", AsyncMock(return_value=[]))
    monkeypatch.setattr(monitoring_sources, "_record_gaps", AsyncMock())
    coverage = CoveragePassBuilder(thesis_id=uuid4(), holding_id=uuid4(), run_id="test", triggered_by="check_now")
    _, candidates = await monitoring_sources.collect_monitoring_sources(
        holding=SimpleNamespace(ticker="IAU", name="iShares Gold Trust"), thesis=SimpleNamespace(interpretation=None),
        previous_price=None, signal_labels_by_id={}, signal_descriptors=[OIL], coverage=coverage,
        session_factory=None, now=datetime.now(timezone.utc),
    )
    assert [c["evidence"]["provider"] for c in candidates] == ["yahoo_finance"]
    details = coverage.sources["fallback_news"]["details"]
    assert details["external"] and details["include_company"] is not gemini_available

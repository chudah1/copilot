"""Exercise live checks with external drivers, including a repeat of the same release."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.jobs.monitoring_run import run_monitoring
from app.models import (
    Holding, MonitoringEvent, Thesis, ThesisClaim, ThesisDecomposition, ThesisEntity, ThesisSignal,
)
from app.models.coverage_pass import CoveragePass
from app.services.ai_monitor import ClassificationResult
from app.services.check_now import run_check_now
from app.services.coverage import CoveragePassBuilder
from app.services.macro_data import Observation
from app.services.macro_monitoring import collect_macro_evidence
from app.services.macro_series import series_for_signal
from app.services.monitoring_pipeline import classify_candidates_for_thesis, signal_search_descriptors_from_claims
from app.services.signal_matching import (
    determine_verdict, enrich_candidates_with_embedding_matches, load_active_decomposition, match_candidates_to_signals,
)


async def oil_position(db, user):
    holding = Holding(user_id=user.id, ticker="IAU", name="iShares Gold Trust", quantity=1,
                      average_cost_basis=100, current_price=100, currency="USD")
    thesis = Thesis(user_id=user.id, holding=holding, status="active",
                    why_own_it="Gold benefits from persistent oil-driven inflation.",
                    must_remain_true="WTI prices remain high.",
                    created_at=datetime.now(UTC) - timedelta(days=30))
    decomp = ThesisDecomposition(thesis=thesis, version=1, status="confirmed")
    for position in (1, 2):
        claim = ThesisClaim(decomposition=decomp, claim_text="WTI crude stays expensive.", position=position)
        entity = ThesisEntity(claim=claim, entity_type="commodity", entity_name="WTI crude")
        db.add(ThesisSignal(entity=entity, active=True, user_confirmed=True, signal_type="macro_series_change",
                            signal_label="WTI crude oil price trend",
                            signal_config_json={"metric": "wti_crude_oil_price", "direction": "supports"}))
    await db.commit()
    return holding, thesis


@pytest.mark.parametrize("trigger", ["monitoring_run", "check_now"])
async def test_oil_checked_with_gemini_down_and_no_duplicate_alert(db, test_user, job_session_factory, trigger):
    holding, thesis = await oil_position(db, test_user)
    today = datetime.now(UTC).date()
    point = Observation(today, 70, today - timedelta(days=1), 80, "https://fred.stlouisfed.org/series/DCOILWTICO")
    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[]),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", return_value=[]),
        patch("app.services.monitoring_sources.collect_news_evidence", side_effect=RuntimeError("RESOURCE_EXHAUSTED")),
        patch("app.services.news_collector.collect_fallback_news", return_value=[]) as fallback,
        patch("app.services.macro_data.get_observation", return_value=point) as feed,
        patch("app.services.monitoring_pipeline.classify_event", return_value=ClassificationResult(
            "warning", "WTI fell from $80 to $70.", "threatens",
        )) as classify,
        patch("app.services.alerts.send_monitoring_alert") as send,
    ):
        if trigger == "monitoring_run":
            await run_monitoring()
        else:
            await run_check_now(holding, thesis, db)
        feed.assert_awaited_once()
        assert feed.await_args.args[0] == "DCOILWTICO"
        assert fallback.await_args.kwargs["include_company"] is True
        assert "WTI" in classify.await_args.kwargs["event_description"]
        assert send.await_count == 1
        assert send.await_args.args[0].evidence.source_url == point.source_url
        await run_monitoring()
        send.assert_awaited_once()
    event = (await db.scalars(select(MonitoringEvent))).one()
    assert (event.event_type, event.verdict, event.raw_data["provider"]) == ("macro_series_change", "threatens", "fred")
    assert len(event.raw_data["evidence"]["matched_signal_ids"]) == 2
    receipts = (await db.scalars(select(CoveragePass))).all()
    assert len(receipts) == 2
    for receipt in receipts:
        sources = receipt.payload["sources"]
        assert "RESOURCE_EXHAUSTED" in sources["gemini_news"]["error"]
        assert receipt.payload["status"] == "partial"
        checks = sources["macro_data"]["details"]["signals"]
        assert len(checks) == 2 and all(r["value"] == 70 and r["status"] == "checked" for r in checks.values())


def test_do_not_search_rejected_signals():
    signal = SimpleNamespace(active=False, signal_label="Brent", signal_type="macro_series_change")
    claim = SimpleNamespace(entities=[SimpleNamespace(signals=[signal])])
    assert signal_search_descriptors_from_claims([claim]) == []


WTI = {
    "signal_id": "oil", "claim_id": "c", "signal_type": "macro_series_change",
    "label": "WTI crude oil price", "metric": "wti_crude_oil_price",
}


@pytest.mark.parametrize("label,metric,expected", [
    ("Oil prices", "oil", None),
    ("Brent crude", "brent_crude_oil_price", "DCOILBRENTEU"),
    ("10-year US TIPS yield", "us_10_year_real_yield", "DFII10"),
    ("Core PCE inflation", "core_pce_yoy", "PCEPILFE"),
    ("Fed funds less core PCE spread", "fed_funds_minus_core_pce", None),
    ("WTI inventory", "wti_crude_oil_price", None),
    ("WTI futures spread", "DCOILWTICO", None),
    ("WTI volatility", "wti_crude_oil_price", None),
    ("Core PCE m/m", "PCEPILFE", None),
    ("Brent vs WTI", "DCOILWTICO", None),
])
def test_only_identifiable_benchmarks(label, metric, expected):
    assert series_for_signal({**WTI, "metric": metric, "label": label}) == expected


def test_benchmark_is_not_the_held_company_quote():
    assert series_for_signal({**WTI, "signal_type": "price_move", "entity_type": "benchmark"}) == "DCOILWTICO"
    assert series_for_signal({**WTI, "signal_type": "price_move", "entity_type": "held_company"}) is None


@pytest.mark.parametrize("current,previous,config,expected", [
    (57.38, 60.4, {}, 1), (79, 80, {}, 0),
    (79, 80, {"threshold": "80", "operator": ">="}, 1),
    (78, 79, {"threshold": "80", "operator": ">="}, 0),
])
async def test_selects_moves_and_actual_threshold_crossings(current, previous, config, expected):
    now = datetime.now(UTC)
    point = Observation(now.date(), current, now.date() - timedelta(days=1), previous, "source")
    coverage = CoveragePassBuilder(uuid4(), uuid4(), "test", "check_now")
    with patch("app.services.macro_data.get_observation", return_value=point):
        items = await collect_macro_evidence([{**WTI, **config}], coverage=coverage, now=now)
    assert len(items) == expected
    assert coverage.status == "complete"
    reading = coverage.sources["macro_data"]["details"]["signals"]["oil"]
    assert reading["series_id"] == "DCOILWTICO" and reading["value"] == current


async def test_outage_does_not_hide_other_readings_or_mark_unknown_series_checked():
    now = datetime.now(UTC)
    point = Observation(now.date(), 79, now.date() - timedelta(days=1), 80, "source")
    coverage = CoveragePassBuilder(uuid4(), uuid4(), "test", "check_now")
    signals = [WTI, {**WTI, "signal_id": "brent", "metric": "brent", "label": "Brent crude"},
               {**WTI, "signal_id": "spread", "label": "Brent-WTI spread"}]
    with patch("app.services.macro_data.get_observation", side_effect=[point, TimeoutError("private_error")]):
        assert not await collect_macro_evidence(signals, coverage=coverage, now=now)
    assert coverage.status == "partial" and "private_error" not in str(coverage.sources)
    checks = coverage.sources["macro_data"]["details"]["signals"]
    assert {k: v["status"] for k, v in checks.items()} == {
        "oil": "checked", "spread": "unsupported", "brent": "unavailable",
    }


async def test_batch_looks_back_to_last_successful_reading_even_after_outage(db, test_user, job_session_factory):
    holding, thesis = await oil_position(db, test_user)
    now = datetime.now(UTC)
    today = now.date()
    days = [today - timedelta(days=i) for i in (3, 2, 1, 0)]
    history = tuple(zip(days, [81, 78, 77, 76]))
    signal = {**WTI, "threshold": "80", "operator": ">="}
    prior = CoveragePassBuilder(thesis.id, holding.id, "previous", "monitoring_run")
    prior.record_source("macro_data", details={"signals": {"oil": {
        "status": "checked", "series_id": "DCOILWTICO", "as_of": days[0].isoformat(), "value": 81,
    }}})
    await prior.persist(db)
    failed = CoveragePassBuilder(thesis.id, holding.id, "outage", "check_now")
    failed.record_source("macro_data", error="unavailable", details={"signals": {"oil": {"status": "unavailable"}}})
    await failed.persist(db)
    await db.commit()
    point = Observation(today, 76, days[-2], 77, "source", history=history)
    with patch("app.services.macro_data.get_observation", return_value=point):
        current = CoveragePassBuilder(thesis.id, holding.id, "today", "check_now")
        [event] = await collect_macro_evidence([signal], coverage=current, now=now, session_factory=job_session_factory)
        assert all(amount in event["description"] for amount in ("$81", "$78", "$76"))
        assert current.sources["macro_data"]["details"]["signals"]["oil"]["value"] == 76
        await current.persist(db)
        await db.commit()
        repeat = CoveragePassBuilder(thesis.id, holding.id, "repeat", "monitoring_run")
        assert not await collect_macro_evidence([signal], coverage=repeat, now=now, session_factory=job_session_factory)


@pytest.mark.parametrize("provider,direction,severity,expected", [
    ("fred", "neutral", "warning", "info"), ("fred", "", "thesis_breaking", "info"),
    ("fred", "supports", "warning", "info"), ("fred", "threatens", "warning", "warning"),
    ("yahoo_finance", "neutral", "warning", "info"),
    ("yahoo_finance", "threatens", "thesis_breaking", "warning"),
])
async def test_no_automatic_warning_for_neutral_moves_or_break_from_headline(provider, direction, severity, expected):
    thesis = Thesis(why_own_it="Gold benefits from sustained inflation.")
    candidate = {
        "event_type": "macro_series_change" if provider == "fred" else "news_or_earnings_candidate",
        "description": "WTI crude fell to $70.", "evidence": {"provider": provider},
    }
    result = ClassificationResult(severity, "A decision is needed now.", direction)
    with patch("app.services.monitoring_pipeline.classify_event", return_value=result):
        [(item, level, analysis)] = await classify_candidates_for_thesis(thesis, [candidate])
    assert level == expected
    if level != severity:
        assert "decision is needed" not in (analysis or "")
    if expected == "info":
        assert determine_verdict(level, item) in {"neutral", "supports"}


async def test_unrelated_iau_filing_is_not_evidence_for_wti_even_with_high_similarity(db, test_user):
    _, thesis = await oil_position(db, test_user)
    claims = (await load_active_decomposition(db, thesis.id)).claims
    filing = {"event_type": "edgar_8k", "description": "IAU executive change",
              "evidence": {"relevant_signals": ["WTI crude oil price trend"]}}
    oil_news = {"event_type": "gemini_news", "description": "WTI crude oil falls 7%", "evidence": {}}
    items = match_candidates_to_signals([filing, oil_news], claims)
    with patch("app.services.news_watch.build_embedding_similarity", return_value=lambda *_: 0.99):
        await enrich_candidates_with_embedding_matches(items, claims)
    assert not filing["evidence"].get("matched_signal_ids")
    assert not filing["evidence"].get("signal_id")
    assert len(oil_news["evidence"]["matched_signal_ids"]) == 2


async def test_driver_headline_reaches_review_without_gemini_or_spot_feed(db, test_user, job_session_factory):
    holding, thesis = await oil_position(db, test_user)
    headline = "WTI crude falls below $65 for the first time in a year"
    story = {"title": headline, "link": "https://example.org/oil", "providerPublishTime": datetime.now(UTC).timestamp()}

    async def search(query):
        return [story] if query == "WTI" else []

    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[]),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", return_value=[]),
        patch("app.services.news_collector.settings.gemini_api_key", ""),
        patch("app.services.news_collector.settings.openai_api_key", ""),
        patch("app.services.news_collector._search_news", side_effect=search),
        patch("app.services.macro_data.get_observation", return_value=None),
        patch("app.services.monitoring_pipeline.classify_event", return_value=ClassificationResult(
            "warning", "WTI is below $65.", "threatens",
        )) as classify,
        patch("app.services.alerts.send_monitoring_alert") as send,
    ):
        await run_check_now(holding, thesis, db)
        await run_monitoring()
    classify.assert_awaited_once()
    args = classify.await_args.kwargs
    assert args["ticker"] == "IAU" and headline in args["event_description"]
    assert args["must_remain_true"] == "WTI prices remain high."
    send.assert_awaited_once()
    event = (await db.scalars(select(MonitoringEvent))).one()
    assert event.raw_data["provider"] == "yahoo_finance"
    assert event.source_url == story["link"] and event.signal_id and event.thesis_id == thesis.id
    assert len(event.raw_data["evidence"]["matched_signal_ids"]) == 2
    for receipt in (await db.scalars(select(CoveragePass))).all():
        assert receipt.payload["status"] == "partial"
        assert receipt.payload["sources"]["macro_data"]["details"]["status"] == "unavailable"
        assert receipt.payload["sources"]["fallback_news"]["details"]["completed"] == 2

"""Exercise all three consumers with real persistence and simulated provider outages."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.jobs.monitoring_run import run_monitoring
from app.models.coverage_pass import CoveragePass
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.monitoring_gap import MonitoringGap
from app.models.thesis import Thesis
from app.services.check_now import _run_historical_audit_with_session, run_check_now
from app.services.edgar import EdgarFiling


async def _position(db, test_user):
    holding = Holding(
        user_id=test_user.id, ticker="AAPL", name="Apple", quantity=2,
        current_price=123, current_value=246, average_cost_basis=100, currency="USD",
    )
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=test_user.id, holding_id=holding.id, status="active",
        why_own_it="Key distribution contracts keep renewing.", source="user",
    )
    db.add(thesis)
    await db.commit()
    return holding, thesis


@pytest.mark.parametrize("trigger", ["check_now", "monitoring_run", "historical_audit"])
async def test_filing_survives_independent_provider_failures(db, test_user, job_session_factory, trigger):
    holding, thesis = await _position(db, test_user)
    today = datetime.now(timezone.utc).date()
    filing = EdgarFiling(
        form_type="8-K", filing_date=today, accession_number="123-456", items=["1.02"],
        document_url="https://www.sec.gov/Archives/example.htm", description="Material contract terminated",
    )
    owner = "app.jobs.monitoring_run" if trigger == "monitoring_run" else "app.services.check_now"

    async def classify(_thesis, candidates, **_):
        return [(c, "warning", "Contract terminated.") for c in candidates]

    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources.fetch_company_data", side_effect=TimeoutError("token=private")),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[filing]) as filings,
        patch("app.services.edgar_extractor.fetch_sec_text", return_value="Short filing."),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", side_effect=TimeoutError) as trades,
        patch("app.services.monitoring_sources.collect_news_evidence", side_effect=ValueError("key=private")) as news,
        patch(f"{owner}.classify_candidates_for_thesis", side_effect=classify),
        patch("app.services.alerts.send_monitoring_alert") as alert,
    ):
        if trigger == "monitoring_run":
            await run_monitoring()
        elif trigger == "check_now":
            result = await run_check_now(holding, thesis, db, send_alerts=False)
            assert result.status == "completed" and result.events_created == 1
            assert result.snapshot is None
        else:
            await _run_historical_audit_with_session(db, thesis_id=thesis.id)

    await db.refresh(holding)
    await db.refresh(thesis)
    receipt = (await db.scalars(select(CoveragePass))).one()
    assert receipt.triggered_by == trigger
    assert receipt.payload["status"] == "partial"
    assert receipt.payload["sources"]["edgar_8k"]["candidates_returned"] == 1
    assert "private" not in str(receipt.payload)
    gaps = (await db.scalars(select(MonitoringGap))).all()
    assert gaps and all("private" not in gap.error_message for gap in gaps)
    assert holding.current_price == 123 and holding.current_value == 246
    events = (await db.scalars(select(MonitoringEvent))).all()
    if trigger == "historical_audit":
        assert filings.await_args.kwargs["since"] == today - timedelta(days=90)
        assert news.await_args.kwargs["days_back"] == 90
        trades.assert_not_awaited()
        assert thesis.historical_audit_status == "partial"
        assert thesis.historical_audit_results[0]["event_type"] == "edgar_8k"
        assert not events and holding.last_monitored_at is None
        alert.assert_not_awaited()
    else:
        trades.assert_awaited_once()
        assert [event.event_type for event in events] == ["edgar_8k"]
        assert holding.last_monitored_at is not None


async def test_skipped_sources_cannot_turn_a_daily_outage_into_a_quiet_check(db, test_user, job_session_factory):
    holding, _ = await _position(db, test_user)
    before = datetime.now(timezone.utc) - timedelta(days=1)
    holding.last_monitored_at = before
    await db.commit()

    async def unsupported(*_, diagnostics, **__):
        diagnostics["unsupported"] = True
        return []

    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", side_effect=unsupported),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", side_effect=unsupported),
        patch("app.services.news_collector.settings.gemini_api_key", ""),
        patch("app.services.alerts.prepare_monitoring_alert") as alert,
    ):
        await run_monitoring()
    await db.refresh(holding)
    assert holding.last_monitored_at.replace(tzinfo=timezone.utc) == before
    receipt = (await db.scalars(select(CoveragePass))).one()
    assert receipt.payload["status"] == "unavailable"
    assert receipt.payload["sources"]["edgar_8k"]["queried"] is False
    assert receipt.payload["sources"]["gemini_news"]["queried"] is False
    assert not (await db.scalars(select(MonitoringEvent))).all()
    alert.assert_not_called()


async def test_daily_lookup_runs_alongside_filings_and_cannot_block_their_results(db, test_user, job_session_factory):
    await _position(db, test_user)
    started, cancelled = asyncio.Event(), asyncio.Event()
    filing_during_lookup = []

    async def slow_market(_ticker):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def filings(*_args, **_kwargs):
        await started.wait()
        filing_during_lookup.append(not cancelled.is_set())
        return []

    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources._COMPANY_TIMEOUT", 0.1),
        patch("app.services.monitoring_sources.fetch_company_data", side_effect=slow_market),
        patch("app.services.monitoring_sources.get_recent_8k_filings", side_effect=filings),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", return_value=[]),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
    ):
        await asyncio.wait_for(run_monitoring(), 5)
    assert filing_during_lookup == [True] and cancelled.is_set()
    receipt = (await db.scalars(select(CoveragePass))).one()
    assert receipt.payload["status"] == "partial"
    assert receipt.payload["sources"]["edgar_8k"]["candidates_returned"] == 0


async def test_daily_pipeline_error_records_failure_instead_of_reusing_last_success(db, test_user, job_session_factory):
    holding, _ = await _position(db, test_user)
    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[]),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", return_value=[]),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
        patch("app.jobs.monitoring_run.match_candidates_to_signals", side_effect=RuntimeError("sensitive")),
    ):
        await run_monitoring()
    receipt = (await db.scalars(select(CoveragePass))).one()
    assert receipt.payload["status"] == "unavailable"
    assert "sensitive" not in str(receipt.payload)
    assert receipt.payload["events_persisted"] == 0
    await db.refresh(holding)
    assert holding.last_monitored_at is None

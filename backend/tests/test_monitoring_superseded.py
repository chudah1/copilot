"""A second connection edits the case while a check waits on a provider."""
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select, update

from app.jobs.edgar_watch import run_edgar_watch
from app.jobs.monitoring_run import run_monitoring
from app.models.coverage_pass import CoveragePass
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.services.check_now import _run_historical_audit_with_session, run_check_now
from app.services.edgar import EdgarFiling


@pytest.fixture
async def position(db, test_user):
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


@pytest.mark.parametrize("trigger,edit", [
    ("check_now", {"why_own_it": "Demand has shifted."}),
    # An edit and revert while the check was running can leave identical text.
    ("check_now", {"case_changed_at": datetime.now(timezone.utc)}),
    ("monitoring_run", {"must_remain_true": "Renewals stay above 80%."}),
    ("edgar_watch", {"what_would_change_my_mind": "A large customer leaves."}),
    ("historical_audit", {"why_own_it": "A new case.", "historical_audit_status": None}),
    ("check_now", {"status": "invalidated"}),
    ("monitoring_run", {"invalidated_at": datetime.now(timezone.utc)}),
])
async def test_rejects_old_assessment(db, position, job_session_factory, trigger, edit):
    holding, thesis = position
    thesis_id = thesis.id
    filing = EdgarFiling(
        form_type="8-K", filing_date=datetime.now(timezone.utc).date(), accession_number="123-456",
        items=["1.02"], document_url="https://www.sec.gov/Archives/example.htm",
        description="Material contract terminated",
    )

    async def classify(_thesis, candidates, **_):
        assert candidates
        async with job_session_factory() as editor:
            await editor.execute(update(Thesis).where(Thesis.id == thesis_id).values(**edit))
            await editor.commit()
        return [(c, "thesis_breaking", "Key contract terminated.") for c in candidates]

    owner = f"app.jobs.{trigger}" if trigger in {"monitoring_run", "edgar_watch"} else "app.services.check_now"
    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.jobs.edgar_watch.async_session", job_session_factory),
        patch("app.jobs.edgar_watch.get_recent_8k_filings", return_value=[filing]),
        patch("app.services.edgar_extractor.fetch_sec_text", return_value="Short filing."),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[filing]),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", return_value=[]),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
        patch(f"{owner}.best_effort_persist_candidate_evidence_chunks"),
        patch(f"{owner}.classify_candidates_for_thesis", side_effect=classify) as classifier,
        patch("app.services.alerts.prepare_monitoring_alert") as prepare,
        patch("app.services.alerts.send_monitoring_alert") as send,
    ):
        if trigger == "monitoring_run":
            await run_monitoring()
        elif trigger == "edgar_watch":
            await run_edgar_watch()
        elif trigger == "historical_audit":
            await _run_historical_audit_with_session(db, thesis_id=thesis_id)
        else:
            assert (await run_check_now(holding, thesis, db)).status == "no_data"

    classifier.assert_awaited_once()
    await db.refresh(thesis)
    await db.refresh(holding)
    assert holding.last_monitored_at is None
    assert thesis.status == edit.get("status", "active")
    assert thesis.historical_audit_status is None
    assert not (await db.scalars(select(MonitoringEvent))).all()
    assert not (await db.scalars(select(CoveragePass))).all()
    prepare.assert_not_called()
    send.assert_not_awaited()


@pytest.mark.parametrize("trigger", ["check_now", "monitoring_run", "historical_audit", "edgar_watch"])
async def test_superseded_outage_or_quiet_pass_does_not_replace_newer_state(db, position, job_session_factory, trigger):
    holding, thesis = position
    thesis_id = thesis.id

    async def collect(*_, coverage=None, **__):
        async with job_session_factory() as editor:
            await editor.execute(update(Thesis).where(Thesis.id == thesis_id).values(
                interpretation={"news_watches": ["renewals"]}, historical_audit_status="ready",
                historical_audit_results=[{"title": "New assessment"}],
            ))
            await editor.commit()
        if trigger == "edgar_watch":
            return []
        coverage.record_source("edgar_8k", error="Temporarily unavailable")
        return None, []

    with (
        patch("app.jobs.monitoring_run.async_session", job_session_factory),
        patch("app.jobs.edgar_watch.async_session", job_session_factory),
        patch("app.jobs.edgar_watch.get_recent_8k_filings", side_effect=collect),
        patch("app.jobs.monitoring_run.collect_monitoring_sources", side_effect=collect),
        patch("app.services.check_now.collect_monitoring_sources", side_effect=collect),
        patch("app.services.alerts.send_monitoring_alert") as send,
    ):
        if trigger == "monitoring_run":
            await run_monitoring()
        elif trigger == "edgar_watch":
            await run_edgar_watch()
        elif trigger == "historical_audit":
            await _run_historical_audit_with_session(db, thesis_id=thesis_id)
        else:
            assert (await run_check_now(holding, thesis, db)).status == "no_data"
    await db.refresh(thesis)
    assert thesis.historical_audit_status == "ready"
    assert thesis.historical_audit_results == [{"title": "New assessment"}]
    assert not (await db.scalars(select(CoveragePass))).all()
    send.assert_not_awaited()

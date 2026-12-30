"""Tests for the activation first-pulse: a freshly-onboarded user must get a real
monitoring pass in their first session, not an unverified 'all calm' dashboard."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.models.coverage_pass import CoveragePass
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.services.check_now import (
    CheckNowResult,
    _holdings_needing_first_pulse,
    _run_first_pulse_with_session,
    run_check_now,
    run_first_pulse,
)

_CHECK_NOW = "app.services.check_now"


async def _add_holding(db, user_id, ticker="AAPL", value=1000.0):
    holding = Holding(
        user_id=user_id,
        ticker=ticker,
        name=ticker,
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=value,
    )
    db.add(holding)
    await db.flush()
    return holding


async def _add_thesis(db, user_id, holding_id, status="active"):
    thesis = Thesis(
        user_id=user_id,
        holding_id=holding_id,
        status=status,
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        must_remain_true="Revenue keeps growing.",
        what_would_change_my_mind="A major revenue miss.",
        confidence="medium",
        review_cadence_days=7,
        interpretation={"watch_hints": []},
        source="ai_assisted",
    )
    db.add(thesis)
    await db.flush()
    return thesis


async def _add_event(db, holding_id, thesis_id, event_type="price_move"):
    event = MonitoringEvent(
        holding_id=holding_id,
        thesis_id=thesis_id,
        event_type=event_type,
        severity="info",
        title="t",
        summary="s",
    )
    db.add(event)
    await db.flush()
    return event


async def test_picks_holding_with_monitorable_thesis_and_no_events(db, test_user):
    holding = await _add_holding(db, test_user.id)
    await _add_thesis(db, test_user.id, holding.id)
    await db.commit()

    pairs = await _holdings_needing_first_pulse(
        db, user_id=test_user.id, holding_id=None, limit=5
    )
    assert [h.id for h, _ in pairs] == [holding.id]


async def test_skips_holding_that_already_has_a_real_event(db, test_user):
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    await _add_event(db, holding.id, thesis.id)  # already pulsed
    await db.commit()

    pairs = await _holdings_needing_first_pulse(
        db, user_id=test_user.id, holding_id=None, limit=5
    )
    assert pairs == []


@pytest.mark.parametrize("replacement", [False, True])
async def test_previous_case_does_not_block_first_pulse_or_manual_check(
    db, test_user, client, auth_headers, replacement,
):
    now = datetime.now(timezone.utc)
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    old = await _add_event(db, holding.id, thesis.id)
    old.created_at = now - timedelta(hours=1)
    holding.last_monitored_at = old.created_at
    if replacement:
        thesis.status = "invalidated"
        thesis = await _add_thesis(db, test_user.id, holding.id)
    else:
        thesis.case_changed_at = now - timedelta(minutes=30)
    await db.commit()

    pairs = await _holdings_needing_first_pulse(db, user_id=test_user.id, holding_id=holding.id, limit=1)
    assert pairs == [(holding, thesis)]

    async def quiet_check(*, coverage, **kwargs):
        coverage.record_source("edgar_8k", queried=True, candidates_returned=0)
        return None, []

    url = f"/api/monitoring/holdings/{holding.id}/check-now"
    with patch(f"{_CHECK_NOW}.collect_monitoring_sources", side_effect=quiet_check) as collect:
        response = await client.post(url, headers=auth_headers)
    assert response.json()["status"] == "running"
    collect.assert_awaited_once()
    await db.refresh(holding)
    assert holding.last_monitored_at.replace(tzinfo=timezone.utc) >= now
    assert not await _holdings_needing_first_pulse(db, user_id=test_user.id, holding_id=holding.id, limit=1)

    # Even without a new event the successful manual receipt is durable.
    response = await client.post(url, headers=auth_headers)
    assert response.json()["status"] == "rate_limited"
    expected = datetime.fromisoformat(response.json()["next_available_at"])
    assert now + timedelta(hours=4) <= expected <= datetime.now(timezone.utc) + timedelta(hours=4)
    result = await run_check_now(holding, thesis, db)
    assert result.status == "rate_limited"
    assert result.next_available_at == expected


@pytest.mark.parametrize("trigger,status,finished,eligible", [
    ("check_now", "unavailable", True, True),
    ("monitoring_run", "complete", False, True),
    ("historical_audit", "complete", True, True),
    ("monitoring_run", "partial", True, False),
    ("check_now", "complete", True, False),
])
async def test_first_pulse_requires_a_successful_live_pass_on_this_revision(
    db, test_user, trigger, status, finished, eligible,
):
    now = datetime.now(timezone.utc)
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    thesis.case_changed_at = now - timedelta(minutes=10)
    db.add_all([
        CoveragePass(
            thesis_id=thesis.id, holding_id=holding.id, run_id="previous", triggered_by="check_now",
            started_at=now - timedelta(minutes=11), finished_at=now - timedelta(minutes=9),
            payload={"status": "complete"},
        ),
        CoveragePass(
            thesis_id=thesis.id, holding_id=holding.id, run_id="current", triggered_by=trigger,
            started_at=now - timedelta(minutes=2), finished_at=now if finished else None,
            payload={"status": status},
        ),
    ])
    await db.commit()
    pairs = await _holdings_needing_first_pulse(db, user_id=test_user.id, holding_id=holding.id, limit=1)
    assert bool(pairs) == eligible


async def test_rewritten_case_keeps_the_recent_lookback_but_not_old_filings(db, test_user):
    now = datetime.now(timezone.utc)
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    thesis.created_at = now - timedelta(days=90)
    thesis.case_changed_at = now - timedelta(hours=1)
    await db.commit()

    async def filings(*, coverage, **kwargs):
        coverage.record_source("edgar_8k", queried=True, candidates_returned=2)
        return None, [
            {"event_type": "edgar_8k", "evidence": {"filing_date": (now - timedelta(days=age)).isoformat()}}
            for age in (30, 7)
        ]

    with (
        patch(f"{_CHECK_NOW}.collect_monitoring_sources", side_effect=filings),
        patch(f"{_CHECK_NOW}.best_effort_persist_candidate_evidence_chunks"),
        patch(f"{_CHECK_NOW}.filter_candidates", return_value=[]) as noise_filter,
    ):
        result = await run_check_now(holding, thesis, db)
    assert result.status == "completed"
    recent, = noise_filter.await_args.args[0]
    assert recent["evidence"]["filing_date"] == (now - timedelta(days=7)).isoformat()


async def test_inactive_only_events_do_not_count_as_pulsed(db, test_user):
    # A holding whose only event is monitoring_inactive has never really been
    # checked — it should still get its first pulse once it has a live thesis.
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    await _add_event(db, holding.id, thesis.id, event_type="monitoring_inactive")
    await db.commit()

    pairs = await _holdings_needing_first_pulse(
        db, user_id=test_user.id, holding_id=None, limit=5
    )
    assert [h.id for h, _ in pairs] == [holding.id]


async def test_skips_holding_with_no_thesis(db, test_user):
    await _add_holding(db, test_user.id)  # no thesis attached
    await db.commit()

    pairs = await _holdings_needing_first_pulse(
        db, user_id=test_user.id, holding_id=None, limit=5
    )
    assert pairs == []


async def test_holding_id_filter_restricts_to_one(db, test_user):
    h1 = await _add_holding(db, test_user.id, ticker="AAPL")
    h2 = await _add_holding(db, test_user.id, ticker="MSFT")
    await _add_thesis(db, test_user.id, h1.id)
    await _add_thesis(db, test_user.id, h2.id)
    await db.commit()

    pairs = await _holdings_needing_first_pulse(
        db, user_id=test_user.id, holding_id=h2.id, limit=5
    )
    assert [h.id for h, _ in pairs] == [h2.id]


async def test_run_with_session_checks_each_and_counts(db, test_user):
    h1 = await _add_holding(db, test_user.id, ticker="AAPL", value=2000)
    h2 = await _add_holding(db, test_user.id, ticker="MSFT", value=1000)
    await _add_thesis(db, test_user.id, h1.id)
    await _add_thesis(db, test_user.id, h2.id)
    await db.commit()

    with patch(f"{_CHECK_NOW}.run_check_now", new_callable=AsyncMock) as m_check:
        m_check.return_value = CheckNowResult(status="completed")
        checked = await _run_first_pulse_with_session(
            db, user_id=test_user.id, holding_id=None, limit=5
        )

    assert checked == 2
    assert m_check.await_count == 2
    # Biggest position first.
    first_holding = m_check.await_args_list[0].args[0]
    assert first_holding.ticker == "AAPL"


async def test_one_failure_does_not_stop_the_rest(db, test_user):
    h1 = await _add_holding(db, test_user.id, ticker="AAPL", value=2000)
    h2 = await _add_holding(db, test_user.id, ticker="MSFT", value=1000)
    await _add_thesis(db, test_user.id, h1.id)
    await _add_thesis(db, test_user.id, h2.id)
    await db.commit()

    async def _flaky(holding, thesis, db, *, send_alerts, trigger):
        if holding.ticker == "AAPL":
            raise RuntimeError("market data outage")
        return CheckNowResult(status="completed")

    with patch(f"{_CHECK_NOW}.run_check_now", side_effect=_flaky) as check, pytest.raises(
        RuntimeError, match="market data outage",
    ):
        await _run_first_pulse_with_session(
            db, user_id=test_user.id, holding_id=None, limit=5
        )

    assert check.await_count == 2  # MSFT still got checked


async def test_first_pulse_rolls_back_after_failed_check(db, test_user):
    h1 = await _add_holding(db, test_user.id, ticker="AAPL", value=2000)
    h2 = await _add_holding(db, test_user.id, ticker="MSFT", value=1000)
    await _add_thesis(db, test_user.id, h1.id)
    await _add_thesis(db, test_user.id, h2.id)
    await db.commit()

    async def _flaky(holding, thesis, db, *, send_alerts, trigger):
        if holding.ticker == "AAPL":
            raise RuntimeError("provider outage")
        return CheckNowResult(status="completed")

    with patch(f"{_CHECK_NOW}.run_check_now", side_effect=_flaky), patch.object(
        db, "rollback", new_callable=AsyncMock, wraps=db.rollback
    ) as m_rollback, pytest.raises(RuntimeError, match="provider outage"):
        await _run_first_pulse_with_session(
            db, user_id=test_user.id, holding_id=None, limit=5
        )

    m_rollback.assert_awaited_once()


async def test_first_pulse_retries_a_running_manual_check(db, test_user, job_session_factory):
    from app.services.work_lease import acquire_lease

    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    await acquire_lease(
        db, f"check:{thesis.id}:initial:check_now", now=datetime.now(timezone.utc), ttl=timedelta(minutes=10),
    )
    await db.commit()

    with (
        patch(f"{_CHECK_NOW}.settings.enable_first_pulse", True),
        patch(f"{_CHECK_NOW}.collect_monitoring_sources") as collect,
        pytest.raises(RuntimeError, match="running"),
    ):
        await run_first_pulse(test_user.id, holding.id, session_factory=job_session_factory, thesis_id=thesis.id)
    collect.assert_not_awaited()


async def test_first_pulse_does_not_follow_a_rewritten_case(db, test_user, job_session_factory):
    holding = await _add_holding(db, test_user.id)
    thesis = await _add_thesis(db, test_user.id, holding.id)
    thesis.case_changed_at = datetime.now(timezone.utc)
    await db.commit()

    with patch(f"{_CHECK_NOW}.settings.enable_first_pulse", True), patch(f"{_CHECK_NOW}.run_check_now") as check:
        await run_first_pulse(test_user.id, holding.id, session_factory=job_session_factory, thesis_id=thesis.id)
    check.assert_not_awaited()


async def test_run_first_pulse_respects_kill_switch(db, test_user):
    holding = await _add_holding(db, test_user.id)
    await _add_thesis(db, test_user.id, holding.id)
    await db.commit()

    with patch(f"{_CHECK_NOW}.settings.enable_first_pulse", False), patch(
        f"{_CHECK_NOW}.async_session"
    ) as m_session:
        await run_first_pulse(test_user.id)

    m_session.assert_not_called()  # short-circuits before opening a session


async def test_run_first_pulse_propagates_session_failure_to_worker(test_user):
    with patch(f"{_CHECK_NOW}.settings.enable_first_pulse", True), patch(
        f"{_CHECK_NOW}.async_session", side_effect=RuntimeError("db down")
    ), pytest.raises(RuntimeError, match="db down"):
        await run_first_pulse(test_user.id)

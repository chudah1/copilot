from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.jobs.post_earnings_eval import (
    _release_targets,
    run_post_earnings_evaluation,
)
from app.models.coverage_pass import CoveragePass
from app.models.earnings_calendar import EarningsCalendar
from app.models.email_outbox import EmailOutbox
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.models.user import User
from app.services.alerts import event_requires_post_earnings_email
from app.services.check_now import CheckNowResult
from app.services.email_outbox import enqueue_email


@pytest.fixture
def today(job_session_factory):
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with (
        patch("app.jobs.post_earnings_eval.async_session", job_session_factory),
        patch("app.jobs.post_earnings_eval.datetime", wraps=datetime) as clock,
    ):
        clock.now.return_value = start + timedelta(hours=8)
        yield start


async def _case(db, user, ticker, report_at, *, previous=None, **changes):
    holding = Holding(user_id=user.id, ticker=ticker, name=ticker, quantity=1, average_cost_basis=100)
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=user.id, holding_id=holding.id, status="active", thesis_kind="company",
        why_own_it="Enterprise workflow demand remains durable.", confidence="medium",
        review_cadence_days=90, source="user", created_at=report_at - timedelta(days=10),
    )
    for key, value in changes.items():
        setattr(thesis, key, value)
    db.add(thesis)
    db.add(EarningsCalendar(ticker=ticker, report_date=report_at, previous_report_date=previous))
    await db.flush()
    return holding, thesis


def _event(*, severity="warning", verdict="threatens"):
    return SimpleNamespace(severity=severity, verdict=verdict)


def test_post_earnings_email_requires_adverse_evidence():
    assert event_requires_post_earnings_email(_event()) is True
    assert event_requires_post_earnings_email(_event(severity="thesis_breaking")) is True
    assert event_requires_post_earnings_email(_event(verdict="supports")) is False
    assert event_requires_post_earnings_email(_event(verdict="neutral")) is False
    assert event_requires_post_earnings_email(_event(severity="info")) is False


@pytest.mark.parametrize(
    ("severity", "verdict", "preferences", "accepted", "expected_email_count"),
    [
        ("warning", "threatens", {"notification_sensitivity": "thesis_breaking_only"}, True, 1),
        ("thesis_breaking", "threatens", {}, False, 1),
        ("info", "supports", {}, True, 0),
        ("warning", "threatens", {"earnings_alerts": False}, True, 0),
        ("warning", "threatens", {"earnings_alerts": "false"}, True, 0),
        ("warning", "threatens", {"email_enabled": False}, True, 0),
    ],
)
@pytest.mark.asyncio
async def test_post_earnings_job_sends_one_adverse_only_email(
    db,
    test_user,
    today,
    severity,
    verdict,
    preferences,
    accepted,
    expected_email_count,
):
    yesterday = today - timedelta(days=1)
    await _case(db, test_user, "NOW", yesterday)
    await db.commit()

    candidate = {
        "event_type": "earnings_call_transcript",
        "description": "NOW reported earnings",
        "evidence": {"signal_direction": verdict, "headline": "New evidence"},
    }

    async def collect(*, coverage, **kwargs):
        # Preferences may change between discovery and the final write.
        test_user.preferences = preferences
        await db.commit()
        coverage.record_source("earnings_call_transcript", candidates_returned=1)
        return None, [candidate]

    with (
        patch("app.services.check_now.collect_monitoring_sources", side_effect=collect),
        patch("app.services.check_now.classify_candidates_for_thesis",
              return_value=[(candidate, severity, "New evidence")]),
        patch("app.services.email.send_earnings_alert_email", return_value=accepted) as send_email,
        patch("app.services.alerts.send_monitoring_alert") as normal_alert,
    ):
        result = await run_post_earnings_evaluation()
        repeat = await run_post_earnings_evaluation()

    assert result["status"] == ("ok" if accepted else "partial")
    assert result["evaluated"] == repeat["already_checked"] == 1
    assert result["emails_sent"] == (expected_email_count if accepted else 0)
    assert result["email_failures"] == (0 if accepted else expected_email_count)
    normal_alert.assert_not_awaited()
    rows = (await db.scalars(select(EmailOutbox))).all()
    assert send_email.await_count == len(rows) == expected_email_count
    event = (await db.execute(select(MonitoringEvent))).scalar_one()
    if expected_email_count:
        row = rows[0]
        assert row.status == ("sent" if accepted else "pending")
        assert row.event_id == event.id
        assert row.kind == "earnings"
        args = send_email.await_args.kwargs
        assert args["idempotency_key"] == row.key == f"earnings:{event.id}"
        assert args["to_email"] == test_user.email
        assert "1 signal affected" in args["subject"]
        assert f"?tab=monitoring&amp;event={event.id}" in args["html_content"]


@pytest.mark.asyncio
async def test_earnings_enqueue_and_events_roll_back_together_then_catch_up_once(db, test_user, today):
    await _case(db, test_user, "NOW", today - timedelta(days=1))
    await db.commit()
    classified = [
        ({"event_type": "earnings_call_transcript", "description": "Retention weakened.",
          "evidence": {"signal_direction": "threatens"}}, "warning", "Retention is lower."),
        ({"event_type": "edgar_8k", "description": "A key contract ended.",
          "evidence": {"signal_direction": "threatens"}}, "thesis_breaking", "The anchor customer left."),
        ({"event_type": "price_move", "description": "Shares rose.",
          "evidence": {"signal_direction": "supports"}}, "info", "Momentum held up."),
    ]

    async def collect(*, coverage, **kwargs):
        coverage.record_source("edgar_8k", candidates_returned=len(classified))
        return None, [candidate for candidate, _, _ in classified]

    async def abort_after_enqueue(*args, **kwargs):
        await enqueue_email(*args, **kwargs)
        raise RuntimeError("Interrupted before commit")

    with (
        patch("app.services.check_now.collect_monitoring_sources", side_effect=collect),
        patch("app.services.check_now.classify_candidates_for_thesis", return_value=classified),
        patch("app.services.email._send_email_via_resend", return_value=True) as send,
    ):
        with patch("app.services.email_outbox.enqueue_email", side_effect=abort_after_enqueue) as enqueue:
            failed = await run_post_earnings_evaluation()
        enqueue.assert_awaited_once()
        assert failed["failed"] == 1
        send.assert_not_awaited()
        assert await db.scalar(select(EmailOutbox)) is None
        assert await db.scalar(select(MonitoringEvent)) is None
        receipt = (await db.scalars(select(CoveragePass))).one()
        assert receipt.payload["status"] == "unavailable" and receipt.payload["events_persisted"] == 0
        assert (await run_post_earnings_evaluation())["emails_sent"] == 1
        assert (await run_post_earnings_evaluation())["already_checked"] == 1

    strongest = (await db.scalars(select(MonitoringEvent).where(MonitoringEvent.severity == "thesis_breaking"))).one()
    send.assert_awaited_once()
    assert "2 signals affected" in send.await_args.args[2]
    assert f"?tab=monitoring&amp;event={strongest.id}" in send.await_args.args[3]
    assert send.await_args.kwargs["idempotency_key"] == f"earnings:{strongest.id}"


@pytest.mark.asyncio
async def test_catch_up_only_recent_releases_for_existing_active_cases(db, test_user, today):
    first_day = today - timedelta(days=3)
    yesterday = today - timedelta(days=1)
    await _case(db, test_user, "CATCH", today + timedelta(days=80), previous=first_day,
                created_at=first_day - timedelta(days=1), status="needs_review")
    await _case(db, test_user, "TWICE", yesterday, previous=yesterday + timedelta(hours=3))
    await _case(db, test_user, "STALE", first_day - timedelta(microseconds=1))
    await _case(db, test_user, "TODAY", today)
    await _case(db, test_user, "NEW", first_day, created_at=first_day + timedelta(days=1))
    await _case(db, test_user, "REWRITTEN", first_day, case_changed_at=yesterday)
    await _case(db, test_user, "DRAFT", yesterday, status="draft")
    await _case(db, test_user, "INVALID", yesterday, invalidated_at=today)
    other = User(email="other@example.com", password_hash="unused")
    db.add(other)
    await db.flush()
    await _case(db, test_user, "MISMATCH", yesterday, user_id=other.id)
    await db.commit()

    with patch("app.jobs.post_earnings_eval.run_check_now", return_value=CheckNowResult(status="completed")) as check:
        result = await run_post_earnings_evaluation()

    assert result["status"] == "ok"
    assert result["evaluated"] == check.await_count == 2
    assert {(call.args[0].ticker, call.kwargs["report_day"]) for call in check.await_args_list} == {
        ("CATCH", first_day.date()), ("TWICE", yesterday.date()),
    }


@pytest.mark.asyncio
async def test_cases_are_rechecked_for_changes_between_discovery_and_execution(db, test_user, today):
    yesterday = today - timedelta(days=1)
    holding, moved = await _case(db, test_user, "MOVED", yesterday)
    _, archived = await _case(db, test_user, "ARCHIVED", yesterday)
    _, rewritten = await _case(db, test_user, "EDITED", yesterday)
    other = User(email="other@example.com", password_hash="unused")
    db.add(other)
    await db.commit()

    async def discover(day):
        targets = await _release_targets(day)
        holding.user_id = moved.user_id = other.id
        archived.invalidated_at = today
        rewritten.case_changed_at = today
        await db.commit()
        return targets

    with (
        patch("app.jobs.post_earnings_eval._release_targets", side_effect=discover),
        patch("app.jobs.post_earnings_eval.run_check_now") as check,
    ):
        result = await run_post_earnings_evaluation()
    check.assert_not_awaited()
    assert result["status"] == "ok"
    assert result["targets"] == result["skipped"] == 3
    assert result["evaluated"] == 0


@pytest.mark.asyncio
async def test_failed_sources_retry_then_quiet_success_is_durable(db, test_user, today):
    reported = today - timedelta(days=2)
    holding, thesis = await _case(db, test_user, "NOW", reported)
    await db.commit()

    async def collect(*, coverage, **kwargs):
        coverage.record_source("edgar_8k", candidates_returned=0,
                               error="Unavailable" if sources.await_count == 1 else None)
        return None, []

    with (
        patch("app.services.check_now.collect_monitoring_sources", side_effect=collect) as sources,
        patch("app.services.email.send_earnings_alert_email") as send,
    ):
        first = await run_post_earnings_evaluation()
        second = await run_post_earnings_evaluation()
        third = await run_post_earnings_evaluation()

    assert first["status"] == "error" and first["no_data"] == 1 and first["evaluated"] == 0
    assert second["status"] == "ok" and second["evaluated"] == 1
    assert third["status"] == "ok" and third["already_checked"] == 1 and third["evaluated"] == 0
    assert sources.await_count == 2
    send.assert_not_awaited()
    passes = (await db.scalars(select(CoveragePass))).all()
    assert len(passes) == 2
    assert {row.payload["status"] for row in passes} == {"unavailable", "complete"}
    for row in passes:
        assert row.thesis_id == thesis.id and row.holding_id == holding.id
        assert row.triggered_by == "post_earnings"
        assert row.run_id.startswith(f"post_earnings:{reported.date().isoformat()}:")


@pytest.mark.asyncio
async def test_one_failed_target_does_not_block_others_or_inflate_completed_count(db, test_user, today):
    for ticker in ("BROKEN", "BUSY", "QUIET", "LIMITED", "FAILED"):
        await _case(db, test_user, ticker, today - timedelta(days=1))
    await db.commit()

    async def check(holding, *args, **kwargs):
        if holding.ticker == "BROKEN":
            raise RuntimeError("failed to evaluate release")
        return CheckNowResult(status={
            "BUSY": "running", "QUIET": "completed", "LIMITED": "rate_limited", "FAILED": "failed",
        }[holding.ticker])

    with patch("app.jobs.post_earnings_eval.run_check_now", side_effect=check):
        result = await run_post_earnings_evaluation()
    assert result["status"] == "partial"
    assert result["targets"] == 5
    assert result["failed"] == result["deferred"] == 2
    assert result["evaluated"] == 1

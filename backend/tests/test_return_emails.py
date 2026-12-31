"""Exercise scheduled return emails through the HTML submitted for delivery."""
from datetime import datetime, timedelta, timezone
from html import unescape
from unittest.mock import patch

import pytest

from app.jobs import onboarding_drip, reengagement
from app.models import Holding, MonitoringEvent, OnboardingState, Thesis


@pytest.fixture
def delivery(monkeypatch, job_session_factory):
    monkeypatch.setattr(onboarding_drip, "async_session", job_session_factory)
    monkeypatch.setattr(reengagement, "async_session", job_session_factory)
    monkeypatch.setattr("app.config.settings.frontend_url", "https://app.example.org/")
    monkeypatch.setattr("app.config.settings.resend_api_key", "test")
    with patch("app.services.email.resend.Emails.send", return_value={"id": "accepted"}) as send:
        yield send


def position(user, ticker="ABC", value=200):
    return Holding(user_id=user.id, ticker=ticker, name="Example", quantity=1,
                   current_value=value, average_cost_basis=100)


async def test_first_reason_email_opens_monitoring_on_the_right_holding(db, test_user, delivery):
    yesterday = datetime.now(timezone.utc) - timedelta(days=2)
    holding = position(test_user, "ABC.A")
    db.add_all([
        OnboardingState(user_id=test_user.id, portfolio_connected_at=yesterday, first_reason_written_at=yesterday),
        Thesis(user_id=test_user.id, holding=holding, status="active", why_own_it="Recurring sales."),
    ])
    await db.commit()
    await onboarding_drip.run_onboarding_drip()
    delivery.assert_called_once()
    assert delivery.call_args.args[1]["idempotency_key"].startswith("onboarding/first-reason/")
    assert 'href="https://app.example.org/dashboard/positions/ABC.A?tab=monitoring"' in delivery.call_args.args[0]["html"]


async def test_day_five_links_to_largest_uncovered_position(db, test_user, delivery):
    db.add_all([
        OnboardingState(user_id=test_user.id, portfolio_connected_at=datetime.now(timezone.utc) - timedelta(days=6)),
        position(test_user, "SMALL", 5), position(test_user, "LARGE", 600),
    ])
    await db.commit()
    await onboarding_drip.run_onboarding_drip()
    delivery.assert_called_once()
    assert delivery.call_args.args[1]["idempotency_key"].startswith("onboarding/uncovered/")
    assert 'href="https://app.example.org/dashboard/positions/LARGE?setup=1"' in delivery.call_args.args[0]["html"]


def inactive_position(db, user):
    now = datetime.now(timezone.utc)
    user.last_seen_at = now - timedelta(days=16)
    user.last_foreground_at = user.last_seen_at
    holding = position(user)
    thesis = Thesis(user_id=user.id, holding=holding, status="needs_review",
                    created_at=now - timedelta(days=30), why_own_it="The contract stays in place.")
    event = MonitoringEvent(
        holding=holding, thesis=thesis, event_type="edgar_8k", severity="thesis_breaking",
        verdict="threatens", title="Contract ended", summary="The distributor ended the agreement.",
        evidence_summary="What changed: The distributor ended the agreement.",
        raw_data={"evidence": {"filing_date": (now - timedelta(days=2)).date().isoformat()}},
        created_at=now - timedelta(days=1),
    )
    db.add_all([OnboardingState(user_id=user.id), event])
    return event


async def test_no_return_email_for_evidence_already_reviewed(db, test_user, delivery):
    from app.models.thesis_review import ThesisReview
    event = inactive_position(db, test_user)
    db.add(ThesisReview(thesis=event.thesis, monitoring_event=event, action="dismissed"))
    await db.commit()
    await reengagement.run_reengagement()
    delivery.assert_not_called()


async def test_one_reminder_opens_the_specific_outstanding_check(db, test_user, delivery):
    event = inactive_position(db, test_user)
    event.evidence_summary = None
    await db.commit()
    await reengagement.run_reengagement()
    await reengagement.run_reengagement()
    delivery.assert_called_once()
    html = unescape(delivery.call_args.args[0]["html"])
    assert event.summary in html
    assert f'href="https://app.example.org/dashboard/positions/ABC?tab=monitoring&event={event.id}"' in html


async def test_reminder_retries_use_the_same_key_until_accepted(db, test_user, delivery):
    inactive_position(db, test_user)
    await db.commit()
    delivery.side_effect = [TimeoutError("delivery status unknown"), {"id": "accepted"}]
    for _ in range(3):
        await reengagement.run_reengagement()
    assert delivery.call_count == 2
    first, retry = [call.args[1]["idempotency_key"] for call in delivery.call_args_list]
    assert first == retry
    assert first.startswith("reengagement/")


async def test_reminders_respect_the_daily_onboarding_cap(db, test_user, delivery):
    from sqlalchemy import select

    inactive_position(db, test_user)
    state = await db.scalar(select(OnboardingState).where(OnboardingState.user_id == test_user.id))
    state.last_email_sent_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db.commit()
    await reengagement.run_reengagement()
    delivery.assert_not_called()


@pytest.mark.parametrize("age", [None, 9, 30, -2])
async def test_no_return_email_for_an_unverified_or_stale_source(db, test_user, delivery, age):
    event = inactive_position(db, test_user)
    date = (datetime.now(timezone.utc) - timedelta(days=age)).isoformat() if age is not None else None
    event.raw_data = {"evidence": {"filing_date": date}}
    await db.commit()
    await reengagement.run_reengagement()
    delivery.assert_not_called()


@pytest.mark.parametrize("reason", ["unknown_visit", "recent_visit", "disabled", "sold", "draft",
                                    "invalidated", "already_decided", "snoozed", "warning_only", "sensitivity"])
async def test_reminder_requires_an_inactive_user_and_live_unresolved_review(db, test_user, delivery, reason):
    from uuid import uuid4
    from app.models.claim_review import ClaimReview
    from app.models.open_loop_dismissal import OpenLoopDismissal

    event = inactive_position(db, test_user)
    now = datetime.now(timezone.utc)
    if reason == "unknown_visit":
        test_user.created_at = now - timedelta(days=30)
        test_user.last_foreground_at = None  # Old login timestamps aren't proof of inactivity.
    elif reason == "recent_visit":
        test_user.last_seen_at = now - timedelta(hours=1)
    elif reason == "disabled":
        test_user.preferences = {"email_enabled": "false"}
    elif reason == "sold":
        event.holding.quantity = 0
    elif reason == "draft":
        event.thesis.status = "draft"
    elif reason == "invalidated":
        event.thesis.invalidated_at = now
    elif reason == "already_decided":
        db.add(ClaimReview(thesis=event.thesis, session_id=uuid4(), status="holds", created_at=now))
    elif reason == "snoozed":
        await db.flush()
        db.add(OpenLoopDismissal(user_id=test_user.id, loop_key=f"claim_review:{event.thesis.id}:general:{event.id}",
                                 dismissed_until=now + timedelta(days=1)))
    elif reason == "warning_only":
        event.severity = "warning"  # One warning alone doesn't open a review.
    elif reason == "sensitivity":
        test_user.preferences = {"notification_sensitivity": "thesis_breaking_only"}
        event.severity = "warning"
        db.add(MonitoringEvent(holding=event.holding, thesis=event.thesis, event_type="edgar_8k",
                               severity="warning", verdict="threatens", title="Earlier evidence", summary="Earlier",
                               created_at=now - timedelta(days=3)))
    await db.commit()
    await reengagement.run_reengagement()
    assert delivery.call_count == 0


async def test_foreground_visit_blocks_reminders_independently_of_settings(
    db, client, test_user, auth_headers, delivery,
):
    inactive_position(db, test_user)
    await db.commit()
    assert (await client.post("/api/auth/foreground")).status_code in {401, 403}
    response = await client.post("/api/auth/foreground", headers=auth_headers)
    assert response.status_code == 204
    settings = await client.put("/api/settings", headers=auth_headers, json={"display_name": "Sam"})
    assert settings.status_code == 200
    assert "last_foreground_at" not in settings.json()
    await db.refresh(test_user)
    assert test_user.last_foreground_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) - timedelta(minutes=1)
    await reengagement.run_reengagement()
    delivery.assert_not_called()


async def test_session_probe_and_token_refresh_do_not_count_as_foreground_visits(
    db, client, test_user, auth_headers, delivery,
):
    from app.services.auth import create_refresh_token

    inactive_position(db, test_user)
    await db.commit()
    assert (await client.get("/api/auth/me", headers=auth_headers)).status_code == 200
    refresh = await client.post("/api/auth/refresh", json={"refresh_token": create_refresh_token(str(test_user.id))})
    assert refresh.status_code == 200
    await reengagement.run_reengagement()
    delivery.assert_called_once()

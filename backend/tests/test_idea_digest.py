"""Exercise the scheduled builder and real outbox, replacing only the email provider."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.jobs import digest_builder as builder
from app.models.digest import Digest
from app.models.email_outbox import EmailOutbox
from app.services.email_outbox import deliver_email
from app.services import research_follows
from tests.test_following_email import digest_send, figure, follow
from tests.test_idea_tracking_job import saved


def changed_idea(user):
    idea = saved(user, "SHIP", title="A private question <here>")
    idea.next_check = "Private information"
    idea.tracks[0].latest = figure(14)
    idea.tracks[0].checked_at = datetime.now(timezone.utc)
    return idea


async def test_idea_only_preview_and_scheduled_email_use_different_consent(
    client, auth_headers, db, test_user, digest_send,
):
    idea = changed_idea(test_user)
    db.add(idea)
    test_user.preferences = {"following_digest": True}
    await db.commit()
    await builder.run_digest_builder()
    digest_send.assert_not_awaited()
    response = await client.post("/api/digests/generate", headers=auth_headers)
    assert response.status_code == 200, response.text
    preview = response.json()["content"]
    assert preview["idea_count"] == preview["following_updated_count"] == 1
    assert preview["company_count"] == 0
    assert "12.00% → 14.00%" in preview["html"]
    assert "Private information" not in str(preview)
    digest_send.assert_not_awaited()
    test_user.preferences = {"idea_email": "digest"}
    await db.commit()
    await builder.run_digest_builder()
    digest_send.assert_awaited_once()
    message = digest_send.await_args.kwargs
    assert f"/research/ideas?id={idea.id}" in message["html_content"]
    assert "12.00% → 14.00%" in message["html_content"]
    assert "private" not in message["subject"].lower()
    assert "Private information" not in str(message)


@pytest.mark.parametrize("overlap", [False, True])
async def test_delivery_does_not_repeat_or_mark_reviewed(
    client, auth_headers, db, test_user, digest_send, overlap,
):
    idea = changed_idea(test_user)
    track = idea.tracks[0]
    db.add(idea)
    if overlap:
        company = follow(test_user, "SHIP", figure(14))
        db.add(company)
    test_user.preferences = {"idea_email": "digest", "following_digest": overlap}
    await db.commit()
    now = datetime.now(timezone.utc)
    await builder.run_digest_builder(now=now)
    message = digest_send.await_args.kwargs["html_content"]
    assert message.count("12.00% → 14.00%") == 1
    assert f"/research/ideas?id={idea.id}" in message
    if overlap:
        assert "company=SHIP" in message
        await db.refresh(company)
        assert company.notified == company.latest and company.reviewed == [figure()]
    await db.refresh(track)
    assert track.notified == track.latest and track.reviewed == figure()
    await builder.run_digest_builder(now=now + timedelta(days=8))
    if not overlap:
        digest_send.assert_awaited_once()
    assert sum("12.00% → 14.00%" in call.kwargs["html_content"] for call in digest_send.await_args_list) == 1
    preview = await client.post("/api/digests/generate", headers=auth_headers)
    assert "12.00% → 14.00%" in preview.json()["content"]["html"]


@pytest.mark.parametrize("action", ["retry", "pause", "disable", "app", "review", "unfollow", "supersede"])
async def test_pending_digest_rechecks_scope_before_retry(
    action, test_user, db, digest_send, job_session_factory,
):
    test_user.preferences = {"idea_email": "digest"}
    idea = changed_idea(test_user)
    track = idea.tracks[0]
    db.add(idea)
    await db.commit()
    digest_send.return_value = False
    await builder.run_digest_builder()
    receipt = (await db.scalars(select(EmailOutbox))).one()
    await db.refresh(track)
    assert receipt.status == "pending" and track.notified == figure()
    if action == "review":
        track.reviewed = track.latest
    elif action == "unfollow":
        idea.tracks.clear()
    elif action == "supersede":
        track.latest = figure(15)
    elif action != "retry":
        test_user.preferences = {**test_user.preferences, **{
            "app": {"idea_email": "app"}, "disable": {"email_enabled": False},
            "pause": {"digest_frequency": "none"},
        }[action]}
    await db.commit()
    digest_send.return_value = True
    sent = await deliver_email(job_session_factory, receipt.id, now=receipt.available_at)
    assert sent == (action == "retry")
    assert digest_send.await_count == (2 if sent else 1)
    await db.refresh(receipt)
    assert receipt.payload == {}
    assert receipt.status == ("sent" if sent else "cancelled")
    if action != "unfollow":
        await db.refresh(track)
        assert track.notified == (figure(14) if sent else figure())
    assert (await db.scalars(select(Digest))).one().status == ("sent" if sent else "ready")


async def test_change_alert_cannot_overtake_inflight_digest(
    test_user, db, digest_send, monkeypatch,
):
    from unittest.mock import AsyncMock
    test_user.preferences = {"idea_email": "digest", "following_alerts": True}
    idea = changed_idea(test_user)
    company = follow(test_user, "SHIP", figure(14))
    db.add_all([company, idea])
    await db.commit()
    monkeypatch.setattr(research_follows, "async_session", builder.async_session)
    alert = AsyncMock(return_value=True)
    monkeypatch.setattr(research_follows, "send_following_alert", alert)

    async def slow_provider(**kwargs):
        await research_follows._deliver_updates(test_user.id, {"SHIP": company.issuer_cik})
        return True

    digest_send.side_effect = slow_provider
    await builder.run_digest_builder()
    digest_send.assert_awaited_once()
    alert.assert_not_awaited()
    await db.refresh(company)
    assert company.notified == company.latest


async def test_delayed_follow_checks_are_gaps_not_fresh_emails(db, test_user, digest_send):
    test_user.preferences = {"idea_email": "digest", "following_digest": True}
    idea = changed_idea(test_user)
    company = follow(test_user, "SHIP", figure(14))
    idea.tracks[0].checked_at = company.checked_at = datetime.now(timezone.utc) - timedelta(hours=49)
    db.add_all([idea, company])
    await db.commit()
    await builder.run_digest_builder()
    html = digest_send.await_args.kwargs["html_content"]
    assert "14.00%" not in html and "couldn’t check" in html
    await db.refresh(company)
    assert company.notified is None
    await db.refresh(idea.tracks[0])
    assert idea.tracks[0].notified == figure()


async def test_retry_cancels_if_a_previously_quiet_check_failed(
    test_user, db, digest_send, job_session_factory,
):
    test_user.preferences = {"following_digest": True}
    company = follow(test_user)
    db.add(company)
    await db.commit()
    digest_send.return_value = False
    await builder.run_digest_builder()
    receipt = (await db.scalars(select(EmailOutbox))).one()
    company.failed_at = datetime.now(timezone.utc)
    await db.commit()
    digest_send.return_value = True
    assert not await deliver_email(job_session_factory, receipt.id, now=receipt.available_at)
    digest_send.assert_awaited_once()

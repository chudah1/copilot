from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import select

from app.config import Settings
from app.jobs import digest_builder as builder
from app.models.digest import Digest
from app.models.email_outbox import EmailOutbox
from app.models.holding import Holding
from app.models.research_follow import ResearchFollow
from app.services import email as mailer, following_email as email, research_follows as follows
from app.services.digest_schedule import next_run
from app.services.email_outbox import deliver_email
from app.services.digest_story import pick_digest_story, story_candidates


def test_sunday_digest_boundary():
    scheduled = datetime(2026, 12, 20, 18, tzinfo=timezone.utc)
    assert next_run(scheduled - timedelta(seconds=1)) == scheduled
    assert next_run(scheduled) == scheduled + timedelta(days=7)


async def test_countdown_respects_settings(client, auth_headers, test_user, db):
    test_user.preferences = {"email_enabled": False}
    await db.commit()
    pulse = await client.get("/api/portfolio/pulse", headers=auth_headers)
    assert pulse.json()["next_digest_at"] is None
    test_user.preferences = {"digest_frequency": "fortnightly"}
    now = datetime.now(timezone.utc)
    db.add(Digest(user_id=test_user.id, status="sent", period_start=now - timedelta(days=7),
                  period_end=now, sent_at=now, content={}))
    await db.commit()
    pulse = await client.get("/api/portfolio/pulse", headers=auth_headers)
    assert datetime.fromisoformat(pulse.json()["next_digest_at"]) == next_run(now + timedelta(days=13))


def figure(value=12, end="2025-12-31"):
    return {
        "key": "operating_margin", "label": "Operating margin", "unit": "percent",
        "period": "ttm", "value": value, "period_end": end, "as_of": "2026-04-30",
        "question": "Is margin <10% or >15%?",
        "sources": [{"url": "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/report.htm",
                     "filed_at": "2026-04-30", "period_end": end}],
    }


def follow(user, ticker="TEST", current=None):
    return ResearchFollow(
        user_id=user.id, ticker=ticker, company_name="A & B <script>",
        questions=[figure()], reviewed=[figure()], latest=[current or figure()],
    )


@pytest.fixture
def delivery(monkeypatch, job_session_factory):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(follows, "async_session", job_session_factory)
    monkeypatch.setattr(follows, "get_company_facts", AsyncMock(return_value=("1", {})))
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [figure(14)])
    monkeypatch.setattr(email, "_send_email_via_resend", send)
    return send


async def test_partial_refresh_alerts_only_on_confirmed_figures_and_keeps_the_other_cursor(
    db, test_user, delivery, monkeypatch, client, auth_headers,
):
    test_user.preferences = {"following_alerts": True}
    row = follow(test_user)
    row.questions = row.reviewed = [figure(), figure()]
    row.notified = row.latest = [figure(16, "2026-03-31"), figure()]
    db.add(row)
    await db.commit()
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [figure(9), figure(15)])
    await follows.refresh_follows()
    await db.refresh(row)
    assert row.failed_at is None and row.latest == [None, figure(15)]
    delivery.assert_awaited_once()
    assert "15.00%" in delivery.await_args.args[3] and "9.00%" not in delivery.await_args.args[3]
    assert row.notified == [figure(16, "2026-03-31"), figure(15)]
    response = await client.post("/api/research/following/TEST/review", headers=auth_headers,
                                 json={"checked_at": row.checked_at.isoformat()})
    assert response.status_code == 200
    await db.refresh(row)
    assert row.reviewed == [figure(), figure(15)]
    assert row.notified == [figure(16, "2026-03-31"), figure(15)]
    # The last sent amendment still protects against a second stale response.
    await follows.refresh_follows()
    await db.refresh(row)
    assert row.latest == [None, figure(15)]
    delivery.assert_awaited_once()


async def test_group_retry_and_independent_review(db, test_user, delivery):
    test_user.preferences = {"following_alerts": True}
    row = follow(test_user)
    db.add_all([row, follow(test_user, "NEXT")])
    await db.commit()
    delivery.side_effect = [False, True]
    with pytest.raises(RuntimeError, match="1 emails failed"):
        await follows.refresh_follows()
    await db.refresh(row)
    assert row.notified is None
    await follows.refresh_follows()
    await follows.refresh_follows()
    assert delivery.call_count == 2
    args = delivery.call_args.args
    assert args[1] == test_user.email
    assert "2 companies" in args[2]
    assert "company=TEST" in args[3] and "company=NEXT" in args[3]
    assert "12.00% → 14.00%" in args[3] and "Revised" in args[3]
    assert "&lt;script&gt;" in args[3] and "&lt;10%" in args[3]
    assert delivery.call_args.kwargs["idempotency_key"] == delivery.call_args_list[0].kwargs["idempotency_key"]
    await db.refresh(row)
    assert row.notified == row.latest == [figure(14)]
    assert row.reviewed == [figure()] and email.changes(row)


@pytest.mark.parametrize("new", [None, figure(9), figure(8, "2026-03-31")])
async def test_missing_or_older_filings_cannot_hide_an_unread_amendment_or_alert(
    db, test_user, delivery, monkeypatch, new,
):
    test_user.preferences = {"following_alerts": True}
    prior = figure(16, "2026-03-31")
    prior["sources"][0]["filed_at"] = "2026-05-03"
    row = follow(test_user, current=prior)
    db.add(row)
    await db.commit()
    checked = row.checked_at
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [new])
    await follows.refresh_follows()
    await db.refresh(row)
    assert row.failed_at and row.checked_at == checked and row.latest == [prior]
    assert row.reviewed == [figure()] and row.notified is None
    # Delivery re-reads pending rows, even if an earlier successful check
    # had already selected this user and ticker before the outage.
    assert await follows._deliver_updates(test_user.id, {"TEST": "1"})
    delivery.assert_not_awaited()
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [prior])
    await follows.refresh_follows()
    await db.refresh(row)
    assert row.failed_at is None and row.latest == row.notified == [prior]
    delivery.assert_awaited_once()
    await follows.refresh_follows()
    delivery.assert_awaited_once()


async def test_opt_in_skips_backlog_and_respects_master(db, test_user, delivery, client, auth_headers, monkeypatch):
    db.add(follow(test_user))
    await db.commit()
    await follows.refresh_follows()
    delivery.assert_not_called()
    response = await client.put("/api/settings", headers=auth_headers, json={"following_alerts": True})
    assert response.status_code == 200 and not response.json()["following_digest"]
    await follows.refresh_follows()
    delivery.assert_not_called()
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [figure(12, "2026-03-31")])
    await follows.refresh_follows()
    assert "(unchanged)" in delivery.call_args.args[3]
    await client.put("/api/settings", headers=auth_headers, json={"email_enabled": False})
    monkeypatch.setattr(follows, "compare_questions", lambda *args: [figure(16, "2026-06-30")])
    await follows.refresh_follows()
    delivery.assert_called_once()


@pytest.fixture
def digest_send(monkeypatch, job_session_factory):
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(builder, "async_session", job_session_factory)
    monkeypatch.setattr(mailer, "send_digest_email", send)
    return send


async def test_digest_requires_provider_acceptance_before_advancing_schedule(db, test_user, monkeypatch, job_session_factory):
    send = Mock(side_effect=[{}, {"id": "accepted"}])
    monkeypatch.setattr(mailer.settings, "resend_api_key", "test-only")
    config = Settings(_env_file=None, frontend_url="https://app.example.test/")
    monkeypatch.setattr(mailer.settings, "frontend_url", config.frontend_url)
    monkeypatch.setattr(mailer.resend.Emails, "send", send)
    monkeypatch.setattr(builder, "async_session", job_session_factory)
    test_user.preferences = {"following_digest": True}
    db.add(follow(test_user))
    await db.commit()

    assert (await builder.run_digest_builder())["status"] == "error"
    pending = (await db.scalars(select(Digest))).one()
    assert pending.status == "pending" and pending.sent_at is None
    assert (await builder.run_digest_builder())["skipped"] == 1
    row = (await db.scalars(select(EmailOutbox))).one()
    assert await deliver_email(job_session_factory, row.id, now=row.available_at)
    await builder.run_digest_builder()
    await db.refresh(pending)
    assert pending.status == "sent" and pending.sent_at is not None and send.call_count == 2
    message = send.call_args.args[0]
    assert message["to"] == [test_user.email]
    assert 'href="https://app.example.test/research?company=TEST"' in message["html"]
    assert 'href="https://app.example.test/settings"' in message["html"]


async def test_disabled_following_cancels_pending_digest(db, test_user, digest_send, job_session_factory):
    test_user.preferences = {"following_digest": True}
    db.add(follow(test_user))
    await db.commit()
    digest_send.return_value = False
    await builder.run_digest_builder()
    row = (await db.scalars(select(EmailOutbox))).one()
    test_user.preferences = {"following_digest": False}
    await db.commit()
    assert not await deliver_email(job_session_factory, row.id, now=row.available_at)
    digest_send.assert_awaited_once()
    await db.refresh(row)
    assert row.status == "cancelled"
    assert (await db.scalars(select(Digest))).one().status == "ready"


async def test_digest_does_not_relabel_failed_checks_as_fresh_or_quiet(db, test_user, digest_send):
    test_user.preferences = {"following_digest": True}
    row = follow(test_user, current=figure(14))
    row.failed_at = datetime.now(timezone.utc)
    db.add(row)
    await db.commit()
    await builder.run_digest_builder()
    content = (await db.scalars(select(Digest))).one().content
    assert content["following_updated_count"] == 0
    assert "No unread" not in content["headline"]
    assert "14.00%" not in content["html"]
    assert "Last successful check" in content["html"]
    # A different company's genuine update should not hide this failure.
    other = follow(test_user, "OTHER", current=figure(15))
    other.checked_at = datetime.now(timezone.utc)
    tickers, preview, html = email.render_following([row, other])
    assert tickers == ["OTHER"] and "OTHER" in preview
    assert "Last successful check" in html and "14.00%" not in html


async def test_follow_only_preview_and_weekly(db, test_user, digest_send, client, auth_headers):
    test_user.preferences = {"story_topics": ["Technology"]}
    db.add(follow(test_user))
    await db.commit()
    result = await client.post("/api/digests/generate", headers=auth_headers)
    assert result.status_code == 200, result.text
    preview = result.json()
    assert preview["status"] == "ready" and preview["content"]["digest_mode"] == "following"
    assert "12.00%" in preview["content"]["html"]
    assert preview["content"]["story"]["reason"] == "You chose technology"
    assert preview["content"]["html"].index("/stories/") < preview["content"]["html"].index("12.00%")
    await builder.run_digest_builder()
    digest_send.assert_not_awaited()
    test_user.preferences = {"following_digest": True, "story_topics": ["Technology"]}
    await db.commit()
    await builder.build_first_digest_for_user(test_user.id)
    digest_send.assert_not_awaited()
    await builder.run_digest_builder()
    await builder.run_digest_builder()
    digest_send.assert_awaited_once()
    assert "company=TEST" in digest_send.await_args.kwargs["html_content"]
    assert preview["content"]["html"] in digest_send.await_args.kwargs["html_content"]
    await db.refresh(test_user)
    assert "consecutive_quiet_weeks" not in test_user.preferences


@pytest.mark.parametrize("enabled", [True, False])
async def test_portfolio_uses_one_digest(db, test_user, digest_send, enabled):
    test_user.preferences = {"following_digest": enabled, "story_topics": ["Payments"]}
    db.add_all([follow(test_user, current=figure(14)), Holding(
        user_id=test_user.id, ticker="MSFT", name="Microsoft", quantity=5,
        average_cost_basis=200, current_value=1000,
    )])
    await db.commit()
    await builder.run_digest_builder()
    digest_send.assert_awaited_once()
    content = (await db.scalars(select(Digest))).one().content
    assert content["holdings_count"] == 1
    assert content["following_updated_count"] == int(enabled)
    assert ("company=TEST" in content["html"]) == enabled
    assert ("company=TEST" in digest_send.await_args.kwargs["html_content"]) == enabled
    assert content["html"].count("/stories/") == int(enabled)
    assert content["html"] in digest_send.await_args.kwargs["html_content"]
    if enabled:
        assert content["story"]["reason"] == "You chose payments"
        assert content["headline"] == "Unread filing updates: TEST"
        assert "12.00% → 14.00%" in content["summary_points"][0]
        assert content["html"].index("company=TEST") < content["html"].index("Your portfolio")
    else:
        assert content["story"] is None


async def test_briefing_highlights_unread_without_changing_review_state(db, test_user, digest_send):
    test_user.preferences = {"following_digest": True}
    changed = follow(test_user, "NVDA", figure(14))
    gap = follow(test_user, "GAP")
    gap.latest = [None]
    db.add_all([follow(test_user, "AAA"), changed, gap])
    await db.commit()
    await builder.run_digest_builder()
    content = (await db.scalars(select(Digest))).one().content
    assert content["subject_line"] == "Unread filing updates: NVDA"
    assert content["following_updated_count"] == 1
    assert content["story"]["reason"] == "Cloud computing · You follow Nvidia"
    html = content["html"]
    assert html.index("company=NVDA") < html.index("No comparable figure") < html.index("/stories/")
    assert "company=AAA" not in html and "1 other company" in html
    assert "Revised" in html and "&lt;script&gt;" in html and "<script>" not in html
    await db.refresh(changed)
    assert changed.notified == changed.latest and changed.reviewed == [figure()]
    digest_send.assert_awaited_once()


@pytest.mark.parametrize("prefs", [{"email_enabled": False}, {"digest_frequency": "none"}])
async def test_story_interest_cannot_bypass_delivery_settings(db, test_user, digest_send, prefs):
    test_user.preferences = {"story_topics": ["Technology"], "following_digest": True, **prefs}
    db.add(follow(test_user))
    await db.commit()
    await builder.run_digest_builder()
    digest_send.assert_not_awaited()


async def test_picker_uses_monday_utc_and_skips_last_delivery_only(db, test_user):
    now = datetime(2026, 12, 20, 23, 59, tzinfo=timezone.utc)
    rows = [follow(test_user, "MA")]
    picks = list(story_candidates(rows, ["Technology"], now))
    assert [p["slug"] for p in picks[:2]] == ["apple-services", "how-nvidia-grew"]
    assert picks[2]["reason"] == "Transaction fees · You follow Mastercard"
    assert picks[3]["reason"] == "Card payments · You follow Mastercard"
    assert picks[-1]["reason"] == "You track operating margin at MA"
    assert next(story_candidates(rows, ["Technology"], now + timedelta(minutes=1))) == picks[1]
    for status, days, pick in [("sent", 14, picks[0]), ("ready", 2, picks[1]), ("failed", 1, picks[1])]:
        db.add(Digest(user_id=test_user.id, status=status, period_start=now - timedelta(days=days+7),
                      period_end=now - timedelta(days=days), content={"story": pick}))
    await db.commit()
    assert await pick_digest_story(db, test_user.id, rows, ["Technology"], now) == picks[1]
    assert await pick_digest_story(db, test_user.id, [], ["Technology"], now) is None
    unknown = follow(test_user)
    unknown.questions = [{"key": "deposits"}]
    assert not list(story_candidates([unknown], [], now))

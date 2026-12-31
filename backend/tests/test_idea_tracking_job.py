from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import Holding, MonitoringEvent, ResearchFollow, Thesis, User
from app.models.saved_research_idea import IdeaTrack, SavedResearchIdea
from app.routes import research_ideas
from app.services import following_email as email, research_follows as follows
from tests.test_following_email import figure, follow
from tests.test_quarterly_research import annual_only, row
from tests.test_saved_research_ideas import IDEA, URL


def saved(user, *tickers, title="Shipping costs", period="ttm"):
    initial = {**figure(), "period": period}
    return SavedResearchIdea(
        user_id=user.id, question_key=uuid4().hex, idea={**IDEA, "title": title},
        tracks=[IdeaTrack(
            ticker=ticker, cik="1", reviewed=initial, latest=initial, notified=initial,
            checked_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        ) for ticker in tickers],
    )


@pytest.fixture
def job(monkeypatch, job_session_factory):
    def report(ticker, cik, facts, today, period):
        current = facts["current"]
        return {
            "ticker": ticker, "company_name": "Test", "status": "available", "as_of": today,
            "period": facts.get("period", period), "period_end": current["period_end"],
            "metrics": [{**current, "definition": "Test metric"}],
        }

    fetch = AsyncMock(return_value=("0000000001", {"cik": 1, "current": figure(14)}))
    build = Mock(side_effect=report)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(follows, "async_session", job_session_factory)
    monkeypatch.setattr(follows, "get_company_facts", fetch)
    monkeypatch.setattr(follows, "build_company_research", build)
    monkeypatch.setattr(email, "_send_email_via_resend", send)
    return fetch, build, send


async def test_follow_check_review_with_real_filing_extraction(
    client, auth_headers, job_session_factory, monkeypatch,
):
    data = {c["ticker"]: {**annual_only(), "entityName": c["name"]} for c in IDEA["companies"]}
    fetch = AsyncMock(side_effect=lambda ticker: ("1", data[ticker]))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(research_ideas, "get_company_facts", fetch)
    monkeypatch.setattr(follows, "get_company_facts", fetch)
    monkeypatch.setattr(follows, "async_session", job_session_factory)
    monkeypatch.setattr(email, "_send_email_via_resend", send)
    await client.put("/api/settings", headers=auth_headers, json={"idea_email": "changes"})
    result = await client.post(URL, headers=auth_headers, json={"idea": IDEA})
    path = f"{URL}/{result.json()['id']}"
    selections = [{"ticker": ticker, "period": "annual", "key": "revenue"} for ticker in data]
    response = await client.put(path + "/follow", headers=auth_headers, json={"selections": selections})
    assert response.status_code == 200, response.text
    original = response.json()["tracks"]
    assert [track["reviewed"]["value"] for track in original] == [460, 460]
    for ticker, value in (("SHIP", 600), ("SHOP", 460)):
        revenue = data[ticker]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        revenue.append(row(value, "2025-01-01", "2025-12-31", "2026-02-20", 5, "10-K"))
    await follows.refresh_follows()
    latest = (await client.get(path, headers=auth_headers)).json()["tracks"]
    assert [track["latest"]["value"] for track in latest] == [600, 460]
    assert [track["reviewed"]["value"] for track in latest] == [460, 460]
    assert "SHIP" in send.await_args.args[3] and "SHOP" not in send.await_args.args[3]

    async def review(track):
        item = {"ticker": track["ticker"], "checked_at": track["checked_at"]}
        return await client.post(path + "/review", headers=auth_headers, json={"items": [item]})

    assert (await review(original[0])).status_code == 409
    assert (await review(latest[1])).status_code == 409  # New date, same value.
    reviewed = await review(latest[0])
    assert reviewed.status_code == 200
    assert reviewed.json()["tracks"][0]["reviewed"] == latest[0]["latest"]
    await follows.refresh_follows()
    send.assert_awaited_once()


@pytest.mark.parametrize("alerts,mode,expect_company,expect_idea", [
    (True, "app", True, False),
    (True, "digest", True, False),
    (False, "changes", False, True),
    (False, "digest", False, False),
])
async def test_recipient_scope_is_checked_again_at_send_time(
    db, test_user, job, alerts, mode, expect_company, expect_idea,
):
    _, _, send = job
    test_user.preferences = {"following_alerts": alerts, "idea_email": mode, "digest_frequency": "none"}
    idea = saved(test_user, "SHIP")
    company = follow(test_user, "SHIP")
    db.add_all([company, idea])
    await db.commit()
    await follows.refresh_follows()
    await db.refresh(company)
    await db.refresh(idea.tracks[0])
    assert (company.notified == company.latest) is expect_company
    assert (idea.tracks[0].notified == idea.tracks[0].latest) is expect_idea
    assert send.await_count == int(expect_company or expect_idea)
    if send.await_count:
        html = send.await_args.args[3]
        assert ("company=SHIP" in html) is expect_company
        assert (str(idea.id) in html) is expect_idea


@pytest.mark.parametrize("company_first", [True, False])
async def test_accepted_alert_suppresses_matching_digest_figures_but_not_other_metrics(
    db, test_user, job, company_first,
):
    _, _, send = job
    test_user.preferences = {
        "following_alerts": company_first, "following_digest": not company_first,
        "idea_email": "digest" if company_first else "changes",
    }
    shared_idea = saved(test_user, "SHIP")
    company = follow(test_user, "SHIP")
    extra = saved(test_user, "SHIP", title="Different period", period="annual")
    db.add_all([company, shared_idea, extra])
    await db.commit()
    send.side_effect = [False, True]
    with pytest.raises(RuntimeError, match="1 emails failed"):
        await follows.refresh_follows()
    shared = shared_idea.tracks[0]
    annual = extra.tracks[0]
    for item in (shared, company, annual):
        await db.refresh(item)
        assert item.notified != item.latest
    await follows.refresh_follows()
    for item in (shared, company, annual):
        await db.refresh(item)
    assert company.notified == company.latest and shared.notified == shared.latest
    assert company.reviewed != company.latest and shared.reviewed != shared.latest
    assert (annual.notified == annual.latest) is not company_first
    assert (str(annual.idea_id) in send.await_args.args[3]) is not company_first


async def test_shared_reports_but_private_grouped_alerts(db, test_user, job):
    fetch, build, send = job
    test_user.preferences = {"following_alerts": True}
    other = User(email="other@example.com", password_hash="unused", preferences={"following_alerts": True})
    db.add(other)
    await db.flush()
    first = saved(test_user, "SHIP", "SHOP", title="A & <script>")
    second = saved(test_user, "SHIP", title="Annual comparison", period="annual")
    private = saved(other, "SHIP", title="Other user's idea")
    db.add_all([first, second, private, follow(test_user, "SHIP")])
    await db.commit()

    await follows.refresh_follows()
    assert sorted(c.args[0] for c in fetch.await_args_list) == ["SHIP", "SHOP"]
    assert sorted((c.args[0], c.args[-1]) for c in build.call_args_list) == [
        ("SHIP", "annual"), ("SHIP", "ttm"), ("SHOP", "ttm"),
    ]
    assert send.await_count == 2
    messages = {call.args[1]: call.args[2:] for call in send.await_args_list}
    subject, html = messages[test_user.email]
    assert "Annual comparison" not in subject and "<script>" not in subject
    assert html.count(f"/research/ideas?id={first.id}") == 1
    assert html.count(f"/research/ideas?id={second.id}") == 1
    assert str(private.id) not in html and "company=SHIP" in html
    assert "A &amp; &lt;script&gt;" in html and "<script>" not in html
    # SHIP (trailing and annual) plus SHOP; the shared SHIP result appears once.
    assert "SHIP" in html and "SHOP" in html and html.count("12.00% → 14.00%") == 3
    assert "Revised" in html and f'href="{figure()["sources"][0]["url"]}"' in html
    other_html = messages[other.email][1]
    assert str(private.id) in other_html and str(first.id) not in other_html and "company=SHIP" not in other_html
    assert "/settings#idea-emails" in other_html
    await follows.refresh_follows()
    assert send.await_count == 2


async def test_digest_and_preview_combine_real_overlaps_without_clearing_user_reviews(db, test_user):
    company = follow(test_user, "SHIP", current=figure(14))
    first = saved(test_user, "SHIP")
    second = saved(test_user, "SHIP", title="Higher costs")
    first.next_check = second.next_check = company.next_check = "Private next check"
    for idea in (first, second):
        idea.tracks[0].latest = {**figure(14), "question": "How did margins change?"}
    db.add_all([company, first, second])
    await db.commit()
    ideas = [(idea.tracks[0], idea.idea["title"]) for idea in (first, second)]
    ticks, preview, html = email.render_following([company], ideas=ideas)
    assert ticks == ["SHIP"] and "14.00%" in preview
    assert html.count("12.00% → 14.00%") == 1 and "Private next check" not in html
    for link in ("company=SHIP", f"ideas?id={first.id}", f"ideas?id={second.id}"):
        assert html.count(link) == 1
    company.mark_notified()
    for track, _ in ideas:
        track.notified = track.latest
    ticks, preview, html = email.render_following([company], ideas=ideas)
    assert not ticks and not preview and "14.00%" not in html
    ticks, preview, html = email.render_following([company], ideas=ideas, delivery=False)
    assert ticks == ["SHIP"] and html.count("12.00% → 14.00%") == 1
    assert company.reviewed == [figure()] and all(track.reviewed == figure() for track, _ in ideas)


async def test_mixed_issuer_filings_cannot_be_emailed_as_idea_updates(db, test_user, job):
    fetch, _, send = job
    test_user.preferences = {"idea_email": "changes"}
    idea = saved(test_user, "SHIP")
    track = idea.tracks[0]
    db.add(idea)
    await db.commit()

    mixed = figure(27)
    source = mixed["sources"][0]
    source["url"] = source["url"].replace("/data/1/", "/data/2/")
    fetch.return_value = ("1", {"current": mixed})
    await follows.refresh_follows()
    send.assert_not_awaited()
    await db.refresh(track)
    assert track.failed_at and track.latest == track.reviewed == track.notified

    # A corrupt legacy comparison without the failure marker is still unsafe.
    track.failed_at = None
    track.latest = mixed
    ideas = [(track, "Shipping costs")]
    assert not email.delivery_keys([], ideas)
    ticks, preview, html = email.render_following([], ideas=ideas)
    assert not ticks and not preview and "27.00%" not in html and "/data/2/" not in html
    assert "couldn’t check" in html


async def test_idea_email_does_not_include_a_previous_owner_of_the_same_ticker(db, test_user, job):
    _, _, send = job
    test_user.preferences = {"following_alerts": True}
    old = follow(test_user, "SHIP", current=figure(14))
    for item in [*old.questions, *old.reviewed, *old.latest]:
        source = item["sources"][0]
        source["url"] = source["url"].replace("/data/1/", "/data/2/")
    db.add_all([old, saved(test_user, "SHIP")])
    await db.commit()
    await follows.refresh_follows()
    await db.refresh(old)
    assert old.notified is None and old.latest[0]["value"] == 14
    send.assert_awaited_once()
    message = send.await_args.args[3]
    assert "Shipping costs" in message and "company=SHIP" not in message and "/data/2/" not in message


async def test_legacy_track_conflicting_with_original_filing_is_quarantined(db, test_user, job, client, auth_headers):
    _, _, send = job
    test_user.preferences = {"following_alerts": True}
    original = saved(test_user, "SHIP", title="Previous owner")
    original.idea.update(mode="filing", checked_on="2025-05-15", sources=[
        {"title": "SHIP · Filed 15 May 2025", "url": "https://www.sec.gov/Archives/edgar/data/2/000000000225000001/report.htm"},
        {"title": "SHOP · Filed 15 May 2025", "url": "https://www.sec.gov/Archives/edgar/data/1/000000000125000001/report.htm"},
    ])
    track = original.tracks[0]
    track.latest = figure(13)
    db.add_all([original, follow(test_user, "SHIP", current=figure(14))])
    await db.commit()
    path = f"{URL}/{original.id}"
    # Recheck at delivery even if the refresh is racing with another worker.
    await follows._deliver_updates(test_user.id, {"SHIP": "1"})
    assert "company=SHIP" in send.await_args.args[3] and "Previous owner" not in send.await_args.args[3]
    await follows.refresh_follows()
    await db.refresh(track)
    assert track.failed_at and track.latest == figure(13) and track.notified == figure()
    send.assert_awaited_once()
    detail = (await client.get(path, headers=auth_headers)).json()
    assert detail["tracks"] == [] and detail["unverified_tickers"] == ["SHIP"]
    assert (await client.get(URL, headers=auth_headers)).json()[0] == detail
    item = {"ticker": "SHIP", "checked_at": track.checked_at.isoformat()}
    assert (await client.post(path + "/review", headers=auth_headers, json={"items": [item]})).status_code == 409
    for key in ("operating_margin", "revenue"):
        body = {"selections": [{"ticker": "SHIP", "key": key, "period": "ttm"}]}
        assert (await client.put(path + "/follow", headers=auth_headers, json=body)).status_code == 422
    stopped = await client.delete(path + "/follow", headers=auth_headers)
    assert stopped.status_code == 200 and "unverified_tickers" not in stopped.json()
    assert await db.scalar(select(IdeaTrack)) is None


async def test_value_change_retries_without_marking_reviewed_or_alerting_on_dates(db, test_user, job):
    fetch, _, send = job
    test_user.preferences = {"following_alerts": True}
    idea = saved(test_user, "SHIP")
    track = idea.tracks[0]
    db.add(idea)
    await db.commit()
    fetch.return_value = ("1", {"current": figure(12, "2026-03-31")})
    await follows.refresh_follows()
    await db.refresh(track)
    assert track.latest["period_end"] == "2026-03-31" and not follows.idea_changed(track)
    send.assert_not_awaited()

    fetch.return_value = ("1", {"current": figure(15, "2026-03-31")})
    send.side_effect = [False, True]
    with pytest.raises(RuntimeError, match="1 emails failed"):
        await follows.refresh_follows()
    await db.refresh(track)
    assert track.notified == track.reviewed == figure() and follows.idea_changed(track, alerts=True)
    await follows.refresh_follows()
    await db.refresh(track)
    assert track.notified == track.latest and track.reviewed == figure()
    assert follows.idea_changed(track) and not follows.idea_changed(track, alerts=True)
    assert send.await_args_list[0].kwargs["idempotency_key"] == send.await_args_list[1].kwargs["idempotency_key"]
    fetch.return_value = ("1", {"current": figure(15, "2026-06-30")})
    await follows.refresh_follows()
    assert send.await_count == 2
    for model in (ResearchFollow, Holding, Thesis, MonitoringEvent):
        assert await db.scalar(select(model)) is None


async def test_gaps_never_erase_or_roll_back_an_unread_change(db, test_user, job):
    fetch, _, send = job
    idea = saved(test_user, "SHIP")
    track = idea.tracks[0]
    db.add(idea)
    await db.commit()
    current = figure(16, "2026-03-31")
    fetch.return_value = ("1", {"current": current})
    await follows.refresh_follows()
    await db.refresh(track)
    last_good, checked = track.latest, track.checked_at
    assert follows.idea_changed(track)

    for company in [
        ("2", {"current": figure(30)}),
        ("1", {"current": figure(30)}),  # Newer than or equal to reviewed, older than latest.
        ("1", {"current": current, "period": "quarterly"}),
        ("1", {"current": {**current, "sources": [{**current["sources"][0], "filed_at": "2026-04-20"}]}}),
        *(("1", {"current": {**current, **bad}}) for bad in (
            {"key": "profit"}, {"unit": "USD"}, {"label": "Gross margin"}, {"sources": []}, {"value": None},
        )),
    ]:
        fetch.return_value = company
        await follows.refresh_follows()
        await db.refresh(track)
        assert track.failed_at and track.checked_at == checked and track.latest == last_good
        assert follows.idea_changed(track) and not follows.idea_changed(track, alerts=True)
    for company in (None, ("1", {"cik": 2, "current": current})):
        fetch.return_value = company
        with pytest.raises(RuntimeError, match="1 refreshes"):
            await follows.refresh_follows()
        await db.refresh(track)
        assert track.failed_at and track.latest == last_good and track.checked_at == checked
    fetch.return_value = ("1", {"current": current})
    await follows.refresh_follows()
    await db.refresh(track)
    assert track.failed_at is None and track.checked_at > checked and follows.idea_changed(track)
    send.assert_not_awaited()


async def test_one_outage_does_not_block_other_companies(db, test_user, job):
    fetch, _, send = job
    test_user.preferences = {"following_alerts": True}
    idea = saved(test_user, "SHIP", "SHOP")
    missing, changed = idea.tracks
    db.add(idea)
    await db.commit()

    async def load(ticker):
        if ticker == "SHIP":
            raise TimeoutError
        return "1", {"current": figure(14)}

    fetch.side_effect = load
    with pytest.raises(RuntimeError, match="1 refreshes"):
        await follows.refresh_follows()
    await db.refresh(missing)
    await db.refresh(changed)
    assert missing.failed_at and missing.latest == missing.reviewed == missing.notified
    assert changed.failed_at is None and changed.notified == changed.latest
    send.assert_awaited_once()
    html = send.await_args.args[3]
    assert "SHOP" in html and "SHIP" not in html


async def test_idea_digest_mode_changes_do_not_reset_unrelated_company_mail_or_replay_an_update(
    db, test_user, client, auth_headers, job,
):
    fetch, _, send = job
    test_user.preferences = {"following_digest": True, "idea_email": "app"}
    idea = saved(test_user, "SHIP")
    row = follow(test_user, "SHIP")
    track = idea.tracks[0]
    db.add_all([idea, row])
    await db.commit()
    await follows.refresh_follows()

    async def update(**body):
        response = await client.put("/api/settings", headers=auth_headers, json=body)
        assert response.status_code == 200
        await db.refresh(row)
        await db.refresh(track)

    await update(idea_email="digest")
    assert track.notified == track.latest and row.notified is None
    await update(digest_frequency="none")
    fetch.return_value = ("1", {"current": figure(17)})
    await follows.refresh_follows()
    await update(digest_frequency="fortnightly")
    assert track.notified == track.latest and row.notified == row.latest
    fetch.return_value = ("1", {"current": figure(18)})
    await follows.refresh_follows()
    await update(idea_email="changes")
    assert track.notified == track.latest and row.notified != row.latest
    assert track.reviewed == figure() and row.reviewed == [figure()]
    await follows.refresh_follows()
    send.assert_not_awaited()


async def test_opt_in_and_master_reenable_skip_backlog_without_reviewing(db, test_user, client, auth_headers, job):
    fetch, _, send = job
    test_user.preferences = {"following_digest": True}
    idea = saved(test_user, "SHIP")
    track = idea.tracks[0]
    db.add(idea)
    await db.commit()
    await follows.refresh_follows()
    for change in ({"idea_email": "changes"}, {"email_enabled": True}):
        response = await client.put("/api/settings", headers=auth_headers, json=change)
        assert response.status_code == 200
        await follows.refresh_follows()
        await db.refresh(track)
        assert track.notified == track.latest and follows.idea_changed(track)
        send.assert_not_awaited()
        if "idea_email" in change:
            await client.put("/api/settings", headers=auth_headers, json={"email_enabled": False})
            fetch.return_value = ("1", {"current": figure(18)})
            await follows.refresh_follows()
    fetch.return_value = ("1", {"current": figure(20)})
    await follows.refresh_follows()
    send.assert_awaited_once()

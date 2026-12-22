from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.jobs.digest_builder import _build_action_queue, build_and_persist_user_digest, run_digest_builder
from app.models.coverage_pass import CoveragePass
from app.models.digest import Digest
from app.models.earnings_calendar import EarningsCalendar
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.onboarding_state import OnboardingState
from app.models.thesis import Thesis
from app.models.user import User
from app.services.auth import hash_password


def _coverage_pass(thesis, finished_at, status, trigger="monitoring_run"):
    return CoveragePass(
        thesis_id=thesis.id, holding_id=thesis.holding_id, run_id=f"{trigger}-{status}",
        triggered_by=trigger, started_at=finished_at - timedelta(minutes=1), finished_at=finished_at,
        payload={"status": status, "sources": {}},
    )


@pytest.mark.parametrize(("status", "receipt", "support"), [
    ("partial", "Some sources were unavailable for AAPL", False),
    ("unavailable", "We couldn’t check AAPL", False),
    ("partial", "Some sources were unavailable for AAPL", True),
])
async def test_incomplete_live_check_is_not_a_quiet_week(db, test_user, status, receipt, support):
    now = datetime.now(timezone.utc)
    test_user.preferences = {"consecutive_quiet_weeks": 2}
    for ticker in ("AAPL", "TSLA"):
        holding = Holding(user_id=test_user.id, ticker=ticker, name=ticker, quantity=1, average_cost_basis=50)
        db.add(holding)
        await db.flush()
        thesis = Thesis(
            holding_id=holding.id, user_id=test_user.id, status="active", thesis_kind="company",
            why_own_it=f"{ticker} renewals are holding up.", confidence="medium", source="user",
        )
        db.add(thesis)
        await db.flush()
        if ticker == "AAPL":
            db.add(_coverage_pass(thesis, now - timedelta(days=2), "complete"))
            db.add(_coverage_pass(thesis, now - timedelta(days=1), status, "check_now"))
            db.add(_coverage_pass(thesis, now - timedelta(minutes=2), "complete", "historical_audit"))
            db.add(_coverage_pass(thesis, now - timedelta(minutes=1), "complete", "edgar_watch"))
            if support:
                db.add(MonitoringEvent(
                    holding_id=holding.id, thesis_id=thesis.id, event_type="gemini_news",
                    severity="info", title="More returning customers", summary="Renewals rose.",
                    verdict="supports", created_at=now - timedelta(hours=23),
                ))
        else:
            db.add(_coverage_pass(thesis, now - timedelta(days=2), "unavailable", "check_now"))
            db.add(_coverage_pass(thesis, now - timedelta(days=1), "complete"))
    await db.commit()
    digest = await build_and_persist_user_digest(
        db, test_user, now=now, period_start=now - timedelta(days=7), period_end=now, send_email=False,
    )
    content = digest.content
    assert content["digest_mode"] == "incomplete_check"
    assert content["stable_holdings_count"] == 1
    assert content["consecutive_quiet_weeks"] == 2
    assert receipt in content["monitoring_receipt"] and receipt in content["summary_points"][int(support)]
    assert "AAPL" in content["headline"] and "AAPL" in content["subject_line"]
    assert "TSLA renewals" in content["html"] and "AAPL renewals" not in content["html"]
    assert "all quiet" not in content["html"] and "Your holdings were quiet" not in content["html"]
    assert "nothing needs a decision" not in content["headline"]
    if support:
        assert "Supporting evidence" in content["html"] and "More returning customers" in content["html"]
        assert "Nothing challenged" not in content["html"] and "Held up this week" not in content["html"]


async def test_list_digests_empty(client, auth_headers):
    response = await client.get("/api/digests", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == []


async def test_list_digests_requires_auth(client):
    response = await client.get("/api/digests")
    assert response.status_code == 403


def test_digest_action_queue_prioritizes_carried_forward_follow_up():
    queue = _build_action_queue(
        open_loops=[
            {
                "loop_key": "open:NVDA",
                "ticker": "NVDA_US_EQ",
                "title": "Revisit the NVDA thesis",
                "detail": "A prior review is still waiting for a decision.",
                "cta_label": "Review thesis ->",
                "cta_href": "/dashboard/positions/NVDA",
                "priority": 1,
                "age_days": 8,
            }
        ],
        events_data=[
            {
                "ticker": "TSLA_US_EQ",
                "title": "Tesla evidence changed",
                "verdict": "threatens",
                "severity": "warning",
                "created_at": datetime.now(timezone.utc),
                "evidence_summary": "Demand evidence needs a closer read.",
            }
        ],
        holdings_with_theses=[],
        missing_theses=[],
        stale_theses=[],
    )

    assert queue[0]["kind"] == "follow_up"
    assert queue[0]["ticker"] == "NVDA"
    assert queue[0]["carried_forward"] is True
    assert queue[1]["kind"] == "evidence"
    assert queue[1]["ticker"] == "TSLA"


async def test_review_digest_marks_only_owned_digest_reviewed(client, auth_headers, db, test_user):
    digest = Digest(
        user_id=test_user.id,
        period_start=datetime.now(timezone.utc) - timedelta(days=7),
        period_end=datetime.now(timezone.utc),
        content={"headline": "A weekly read"},
        status="sent",
    )
    db.add(digest)
    await db.commit()
    await db.refresh(digest)

    response = await client.post(f"/api/digests/{digest.id}/review", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["reviewed_at"] is not None

    stored = await db.get(Digest, digest.id)
    assert stored is not None
    await db.refresh(stored)
    assert stored.reviewed_at is not None

    repeat_response = await client.post(f"/api/digests/{digest.id}/review", headers=auth_headers)
    assert repeat_response.status_code == 200
    assert repeat_response.json()["reviewed_at"] == response.json()["reviewed_at"]

    other_user = User(email="other-digest@example.com", password_hash=hash_password("testpass123"))
    db.add(other_user)
    await db.flush()
    other_digest = Digest(
        user_id=other_user.id,
        period_start=digest.period_start,
        period_end=digest.period_end,
        content={},
        status="sent",
    )
    db.add(other_digest)
    await db.commit()

    foreign_response = await client.post(f"/api/digests/{other_digest.id}/review", headers=auth_headers)
    assert foreign_response.status_code == 404


async def test_digest_builder_records_missing_and_stale_theses(db, job_session_factory):
    user = User(email="digest@example.com", password_hash=hash_password("testpass123"))
    db.add(user)
    await db.flush()

    fresh_holding = Holding(user_id=user.id, ticker="AAPL", name="Apple", quantity=10, average_cost_basis=100, current_value=1000)
    stale_holding = Holding(user_id=user.id, ticker="MSFT", name="Microsoft", quantity=5, average_cost_basis=200, current_value=1000)
    missing_holding = Holding(user_id=user.id, ticker="TSLA", name="Tesla", quantity=2, average_cost_basis=300, current_value=600)
    db.add_all([fresh_holding, stale_holding, missing_holding])
    await db.flush()

    db.add(
        Thesis(
            user_id=user.id,
            holding_id=fresh_holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="Apple remains a quality compounder.",
            confidence="high",
            review_cadence_days=7,
            source="user",
        )
    )
    db.add(
        Thesis(
            user_id=user.id,
            holding_id=stale_holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="Microsoft compounds cloud demand.",
            confidence="high",
            review_cadence_days=7,
            source="user",
            updated_at=datetime.now(timezone.utc) - timedelta(days=100),
        )
    )
    db.add(
        EarningsCalendar(
            ticker="AAPL",
            report_date=datetime.now(timezone.utc) + timedelta(days=9),
            source="test",
        )
    )
    await db.commit()

    with patch("app.jobs.digest_builder.async_session", job_session_factory):
        with patch("app.jobs.digest_builder.send_digest_email", new_callable=AsyncMock, return_value=True) as send_mock:
            await run_digest_builder()

    digest = (await db.execute(select(Digest))).scalar_one()
    html = digest.content["html"]
    assert digest.status == "sent"
    assert "Apple remains a quality compounder." in html
    assert "Your holdings were quiet this week." in html
    assert "Monitoring receipt" in html
    assert "Missing reasons" in html
    assert digest.content["stable_holdings_count"] == 2
    assert digest.content["headline"] == "1 thesis went stale this week."
    assert digest.content["digest_mode"] == "quiet_week"
    # Quiet week leads the subject with the most open-worthy hook — here the upcoming AAPL earnings.
    # (Exact day count depends on when the builder runs relative to row creation, so match loosely.)
    assert digest.content["subject_line"].startswith("AAPL reports in ")
    assert digest.content["subject_line"].endswith(" days — here's what to watch")
    assert digest.content["missing_theses_count"] == 1
    assert digest.content["stale_theses_count"] == 1
    assert digest.content["open_loops_count"] == 2
    assert any(loop["ticker"] == "MSFT" and loop["loop_type"] == "weak_thesis" for loop in digest.content["open_loops"])
    assert any(loop["ticker"] == "AAPL" and loop["loop_type"] == "weak_thesis" for loop in digest.content["open_loops"])
    assert any("Stale theses: MSFT" == point for point in digest.content["summary_points"])
    assert digest.content["next_earnings"]["ticker"] == "AAPL"
    assert "Upcoming:" in html
    assert "Still open" in html
    assert "AAPL still needs a clearer written case." in html
    assert "MSFT still needs a clearer written case." in html
    # No onboarding profile recorded for this user, so the receipt uses the neutral quiet-week copy.
    assert "Checked 3 holdings — all quiet." in digest.content["monitoring_receipt"]
    send_mock.assert_awaited_once()
    assert send_mock.await_args.kwargs["subject"] == digest.content["subject_line"]


async def test_digest_happy_path_after_monitoring_event(client, auth_headers, db, test_user, job_session_factory, monkeypatch):
    # Match the currency in StubCompanyData below so this really is a price move.
    monkeypatch.setattr("app.routes.portfolio.fetch_company_overview", AsyncMock(return_value={
        "name": "Apple", "sector": "Technology", "country": "US", "currency": "USD",
    }))
    monkeypatch.setattr("app.services.valuation.get_fx_rate", AsyncMock(return_value=0.8))
    holding_response = await client.post(
        "/api/portfolio/holdings",
        json={"ticker": "AAPL", "name": "Apple", "quantity": 10, "average_cost_basis": 150},
        headers=auth_headers,
    )
    holding = holding_response.json()

    db_holding = await db.get(Holding, holding["id"])
    db_holding.current_price = 150
    db_holding.current_value = 1200
    await db.commit()

    create_response = await client.post(
        "/api/theses",
        json={
            "holding_id": holding["id"],
            "status": "active",
            "thesis_kind": "company",
            "why_own_it": "I own it for resilient ecosystem demand.",
            "must_remain_true": "Customer demand remains strong.",
            "what_would_change_my_mind": "A sustained demand slowdown.",
            "confidence": "high",
            "review_cadence_days": 7,
            "interpretation": {
                "watch_hints": [
                    {"kind": "price_move_pct", "threshold": 10.0, "rationale": "Review sharp moves."}
                ]
            },
            "source": "ai_assisted",
        },
        headers=auth_headers,
    )
    thesis_id = create_response.json()["id"]

    from app.jobs.monitoring_run import run_monitoring

    class StubCompanyData:
        ticker = "AAPL"
        name = "Apple"
        sector = "Technology"
        industry = "Consumer Electronics"
        current_price = 170.0
        market_cap = None
        pe_ratio = None
        revenue_growth_yoy = None
        earnings_growth_yoy = None
        dividend_yield = None
        description = ""
        recent_news = []
        upcoming_earnings_date = None
        recent_earnings_surprise_pct = None
        news_items = []
        earnings_calls = []
        recent_fiscal_quarters = []
        currency = "USD"
        provider_payload = {"quote": {"Global Quote": {"05. price": "170.0"}}}

    classification = type("Classification", (), {"severity": "warning", "analysis": "The move should be reviewed against the thesis."})()

    with patch("app.jobs.monitoring_run.settings") as mock_settings:
        mock_settings.alpha_vantage_api_key = "test-key"
        mock_settings.market_data_provider = "alpha_vantage"
        with (
            patch("app.jobs.monitoring_run.async_session", job_session_factory),
            patch("app.services.monitoring_sources.fetch_company_data", AsyncMock(return_value=StubCompanyData())),
            patch("app.services.monitoring_sources.get_recent_8k_filings", AsyncMock(return_value=[])),
            patch("app.services.monitoring_sources.get_recent_form4_transactions", AsyncMock(return_value=[])),
            patch("app.services.monitoring_sources.collect_news_evidence", AsyncMock(return_value=[])),
            patch("app.services.monitoring_pipeline.classify_event", AsyncMock(return_value=classification)),
        ):
            await run_monitoring()

    with patch("app.jobs.digest_builder.async_session", job_session_factory):
        with patch("app.jobs.digest_builder.send_digest_email", new_callable=AsyncMock, return_value=True) as send_mock:
            await run_digest_builder()

    digest = (await db.execute(select(Digest).where(Digest.user_id == test_user.id))).scalar_one()
    assert digest.status == "sent"
    assert "Your reason" in digest.content["html"]  # mono section label on the event card
    assert "I own it for resilient ecosystem demand." in digest.content["html"]
    assert digest.content["events_count"] == 1
    assert digest.content["stable_holdings_count"] == 0
    # One warning-grade event is below the claim check-in's review threshold
    # (two warnings, or one thesis-breaking), so the email reports evidence
    # without claiming a review the app wouldn't ask for.
    assert digest.content["headline"] == "Evidence came in on 1 of your reasons — nothing needs a decision."
    assert digest.content["digest_mode"] == "events"
    assert digest.content["subject_line"] == "Evidence noted on 1 reason — no decisions needed"
    assert digest.content["summary_points"][0].startswith("AAPL:")
    assert "Monitoring receipt" in digest.content["html"]
    event = (await db.execute(select(MonitoringEvent))).scalar_one()
    assert f"/dashboard/positions/AAPL?tab=monitoring&amp;event={event.id}" in digest.content["html"]
    send_mock.assert_awaited_once()
    assert send_mock.await_args.kwargs["subject"] == "Evidence noted on 1 reason — no decisions needed"

    thesis = await client.get(f"/api/theses/{thesis_id}", headers=auth_headers)
    assert thesis.status_code == 200


async def test_digest_builder_rolls_back_failed_user_and_continues(db, job_session_factory):
    first_user = User(email="broken@example.com", password_hash=hash_password("testpass123"))
    second_user = User(email="healthy@example.com", password_hash=hash_password("testpass123"))
    db.add_all([first_user, second_user])
    await db.flush()

    first_holding = Holding(user_id=first_user.id, ticker="AAPL", name="Apple", quantity=10, average_cost_basis=100, current_value=1000)
    second_holding = Holding(user_id=second_user.id, ticker="MSFT", name="Microsoft", quantity=5, average_cost_basis=200, current_value=1000)
    db.add_all([first_holding, second_holding])
    await db.flush()

    db.add_all([
        Thesis(
            user_id=first_user.id,
            holding_id=first_holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="Apple remains resilient.",
            confidence="high",
            review_cadence_days=7,
            source="user",
        ),
        Thesis(
            user_id=second_user.id,
            holding_id=second_holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="Microsoft compounds cloud demand.",
            confidence="high",
            review_cadence_days=7,
            source="user",
        ),
    ])
    await db.commit()

    async def flaky_send(*, to_email: str, subject: str, html_content: str) -> bool:
        if to_email == "broken@example.com":
            raise RuntimeError("SMTP outage")
        return True

    with patch("app.jobs.digest_builder.async_session", job_session_factory):
        with patch("app.jobs.digest_builder.send_digest_email", new=flaky_send):
            await run_digest_builder()

    digests = (await db.execute(select(Digest).order_by(Digest.user_id))).scalars().all()
    assert len(digests) == 1
    assert digests[0].user_id == second_user.id
    assert digests[0].status == "sent"


async def test_digest_builder_uses_hearsay_profile_copy(db, job_session_factory):
    user = User(email="story@example.com", password_hash=hash_password("testpass123"))
    db.add(user)
    await db.flush()

    db.add(
        OnboardingState(
            user_id=user.id,
            investor_profile="hearsay_driven",
        )
    )

    holding = Holding(
        user_id=user.id,
        ticker="NVDA",
        name="NVIDIA",
        quantity=4,
        average_cost_basis=500,
        current_value=2400,
    )
    db.add(holding)
    await db.flush()

    db.add(
        Thesis(
            user_id=user.id,
            holding_id=holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="AI demand should keep driving datacenter GPU growth.",
            confidence="medium",
            review_cadence_days=7,
            source="user",
            updated_at=datetime.now(timezone.utc) - timedelta(days=120),
        )
    )
    await db.commit()

    with patch("app.jobs.digest_builder.async_session", job_session_factory):
        with patch("app.jobs.digest_builder.send_digest_email", new_callable=AsyncMock, return_value=True):
            await run_digest_builder()

    digest = (await db.execute(select(Digest).where(Digest.user_id == user.id))).scalar_one()
    assert digest.content["investor_profile"] == "hearsay_driven"
    # Hearsay-profile quiet-week receipt frames the check against the reasons the user attached.
    assert "against your reasons" in digest.content["monitoring_receipt"]
    assert "Would the same story still convince you today" in (digest.content["quiet_nudge"] or "")


async def test_digest_headline_flags_review_only_when_check_in_asks(db, test_user):
    """The email must agree with the app: a thesis_breaking event crosses the
    claim check-in threshold and reads 'needs review'; see the happy-path test
    for the below-threshold 'evidence came in' case."""
    from app.models.research_follow import ResearchFollow

    now = datetime.now(timezone.utc)
    metric = dict(key="operating_margin", label="Operating margin", question="How much is left?",
                  unit="percent", period="ttm", period_end="2025-12-31", value=10, sources=[])
    db.add(ResearchFollow(user_id=test_user.id, ticker="COST", company_name="Costco",
                          questions=[metric], reviewed=[metric], latest=[{**metric, "value": 11}]))
    holding = Holding(
        user_id=test_user.id,
        ticker="NOW",
        name="ServiceNow",
        quantity=1,
        average_cost_basis=100,
        current_price=100,
        current_value=100,
    )
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Workflow lock-in.",
        confidence="medium",
        review_cadence_days=7,
        source="user",
    )
    db.add(thesis)
    await db.flush()
    db.add(_coverage_pass(thesis, now - timedelta(hours=1), "partial"))
    db.add(
        MonitoringEvent(
            holding_id=holding.id,
            thesis_id=thesis.id,
            event_type="gemini_news",
            severity="thesis_breaking",
            title="Break condition occurred",
            summary="A stated break condition occurred.",
            verdict="threatens",
            created_at=now - timedelta(days=1),
        )
    )
    await db.commit()

    digest = await build_and_persist_user_digest(
        db,
        test_user,
        now=now,
        period_start=now - timedelta(days=7),
        period_end=now,
        send_email=False,
        update_streak=False,
    )
    await db.commit()

    assert digest.content["headline"] == "1 of your reasons needs review this week."
    assert "Some sources were unavailable for NOW" in digest.content["monitoring_receipt"]
    assert "all quiet" not in digest.content["html"]
    html = digest.content["html"]
    assert html.index("needs review") < html.index("company=COST") < html.index("/stories/")
    assert digest.content["following_updated_count"] == 1


async def test_digest_summary_points_include_open_loop_when_room(db, test_user):
    now = datetime.now(timezone.utc)
    holding = Holding(
        user_id=test_user.id,
        ticker="ADBE",
        name="Adobe",
        quantity=3,
        average_cost_basis=300,
        current_price=320,
        current_value=960,
    )
    db.add(holding)
    await db.flush()
    db.add(
        Thesis(
            user_id=test_user.id,
            holding_id=holding.id,
            status="active",
            thesis_kind="company",
            why_own_it="Creative pricing power compounds.",
            confidence="medium",
            review_cadence_days=14,
            source="user",
            updated_at=now - timedelta(days=140),
        )
    )
    await db.commit()

    digest = await build_and_persist_user_digest(
        db,
        test_user,
        now=now,
        period_start=now - timedelta(days=7),
        period_end=now,
        send_email=False,
        update_streak=False,
    )
    await db.commit()

    assert digest.content["open_loops_count"] == 1
    assert "Still open: ADBE needs a decision on your reason." in digest.content["summary_points"]

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.background_work import BackgroundWork
from app.models.coverage_pass import CoveragePass
from app.models.email_outbox import EmailOutbox
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.monitoring_gap import MonitoringGap
from app.models.thesis import Thesis
from app.services.check_now import CheckNowResult, run_check_now, run_check_now_background
from app.services.market_data import CompanyData, MAX_CURRENT_TRANSCRIPT_AGE_DAYS


@pytest.fixture(autouse=True)
def _stub_edgar():
    """run_check_now pulls live 8-K filings and Form 4 transactions from SEC
    EDGAR for the holding's ticker; with a real ticker a fresh filing injects
    an extra event and breaks count assertions. Stub both fetches off."""
    with patch(
        "app.services.monitoring_sources.get_recent_8k_filings", new_callable=AsyncMock, return_value=[]
    ), patch(
        "app.services.monitoring_sources.get_recent_form4_transactions", new_callable=AsyncMock, return_value=[]
    ):
        yield


def _make_company_data(ticker="AAPL", current_price=120.0):
    return CompanyData(
        ticker=ticker,
        name="Apple",
        sector="Technology",
        industry="Consumer Electronics",
        current_price=current_price,
        market_cap=None,
        pe_ratio=None,
        revenue_growth_yoy=None,
        earnings_growth_yoy=None,
        dividend_yield=None,
        description="",
        recent_news=[],
        upcoming_earnings_date=None,
        recent_earnings_surprise_pct=None,
        news_items=[],
        provider_payload={},
    )


async def test_first_check_opens_one_review_then_clears_it(client, monkeypatch, db):
    import json
    from types import SimpleNamespace

    from app.config import settings

    monkeypatch.setattr(settings, "enable_first_pulse", True)
    monkeypatch.setattr(settings, "run_work_inline", True)
    monkeypatch.setattr(settings, "openai_api_key", "test-only")
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    signup = await client.post("/api/auth/register", json={"email": "flow@example.com", "password": "test-only-123"})
    assert signup.status_code == 201
    holding = await client.post("/api/portfolio/holdings", json={
        "ticker": "AAPL", "name": "Apple", "quantity": 1, "average_cost_basis": 120,
    })
    assert holding.status_code == 201
    item = {"event_type": "gemini_news", "description": "Apple ended its dividend.",
            "evidence": {"headline": "Apple ended its dividend."}}
    reply = json.dumps({"basis": "breach", "direction": "threatens", "scope": "direct",
                        "stage": "completed", "trigger": "decisive", "condition_ids": ["break1"],
                        "observation_ids": ["fact1"], "analysis": "Apple ended its dividend."})
    with (
        patch("app.services.monitoring_sources.fetch_company_data", return_value=_make_company_data()),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[item]),
        patch("openai.AsyncOpenAI") as provider,
        patch("app.services.email_outbox.deliver_email") as deliver,
    ):
        provider.return_value.chat.completions.create = AsyncMock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply))]))
        saved = await client.post("/api/theses", json={
            "holding_id": holding.json()["id"], "status": "active",
            "why_own_it": "I rely on the dividend for income.",
            "what_would_change_my_mind": "Ending the dividend breaks my case.",
        })
        assert saved.status_code == 201
        deliver.assert_not_awaited()  # First check is in-app only.
    loops = await client.get("/api/dashboard/open-loops")
    reviews = [row for row in loops.json() if row["loop_type"] == "claim_review"]
    assert len(reviews) == 1
    event_id = reviews[0]["loop_key"].split(":")[-1]
    assert reviews[0]["cta_href"] == f"/dashboard/positions/AAPL?tab=monitoring&event={event_id}"
    dismissed = await client.post(f"/api/monitoring/events/{event_id}/review", json={"action": "not_relevant"})
    assert dismissed.status_code == 200 and dismissed.json()["thesis"]["status"] == "active"
    after = (await client.get("/api/dashboard/open-loops")).json()
    assert not any(row["loop_type"] == "claim_review" for row in after)
    assert (await client.get("/api/portfolio/pulse")).json()["pulses"][0]["unresolved_event_count"] == 0
    assert await db.scalar(select(EmailOutbox.id)) is None


async def test_check_now_preserves_baseline_watch_without_warning_during_outage(db, test_user):
    from app.models import ThesisDecomposition
    from app.services.decomposition import ensure_signal_floor

    holding = Holding(user_id=test_user.id, ticker="AAPL", name="Apple", quantity=1,
                      average_cost_basis=100, current_price=100, current_value=100, currency="USD")
    thesis = Thesis(user_id=test_user.id, holding=holding, status="active", why_own_it="I like the products.")
    decomp = ThesisDecomposition(thesis=thesis, version=1, status="confirmed", monitorability="low")
    db.add(decomp)
    await db.flush()
    assert await ensure_signal_floor(db, thesis, holding, decomp)
    # Older saved hints have IDs and thresholds but no record of their origin.
    [hint] = thesis.interpretation["watch_hints"]
    thesis.interpretation = {"watch_hints": [{k: hint[k] for k in ("kind", "threshold", "signal_id", "claim_id")}]}
    await db.commit()
    with (
        patch("app.services.monitoring_sources.fetch_company_data", return_value=_make_company_data()),
        patch("app.services.valuation.get_fx_rate", return_value=1.0),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
        patch("app.services.monitoring_pipeline.classify_event", return_value=None),
        patch("app.services.alerts.send_monitoring_alert") as send,
    ):
        await run_check_now(holding, thesis, db, send_alerts=True)
    event = (await db.scalars(select(MonitoringEvent))).one()
    assert str(event.signal_id) == hint["signal_id"]
    assert (event.severity, event.verdict) == ("info", "neutral")
    send.assert_not_awaited()


async def test_check_now_creates_monitoring_events(client, auth_headers, db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        must_remain_true="Revenue keeps growing.",
        what_would_change_my_mind="A major revenue miss.",
        confidence="high",
        review_cadence_days=7,
        interpretation={
            "watch_hints": [
                {"kind": "price_move_pct", "threshold": 10.0, "rationale": "Large moves."}
            ]
        },
        source="ai_assisted",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(current_price=120.0)
    classification = type(
        "Classification", (), {"severity": "warning", "analysis": "Price moved."}
    )()

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.monitoring_pipeline.classify_event",
        new_callable=AsyncMock,
        return_value=classification,
    ):
        response = await client.post(
            f"/api/monitoring/holdings/{holding.id}/check-now",
            headers=auth_headers,
        )

    # The HTTP test client waits for the inline worker wake-up after responding.
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert data["events_created"] == 0

    events = (await db.execute(MonitoringEvent.__table__.select())).all()
    assert len(events) >= 1

    # The check stamps last_monitored_at so the dashboard can show "checked X ago".
    await db.refresh(holding)
    assert holding.last_monitored_at is not None


async def test_daily_event_cannot_use_manual_cooldown(client, auth_headers, db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        confidence="high",
        review_cadence_days=7,
        source="user",
    )
    db.add(thesis)
    await db.flush()

    # Create a recent event (within the 4-hour window)
    recent_event = MonitoringEvent(
        holding_id=holding.id,
        thesis_id=thesis.id,
        event_type="price_move",
        severity="warning",
        title="Review AAPL",
        summary="Price moved significantly.",
    )
    db.add(recent_event)
    await db.commit()

    with patch("app.services.check_now.run_check_now_background", new_callable=AsyncMock) as run:
        response = await client.post(f"/api/monitoring/holdings/{holding.id}/check-now", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["status"] == "running"
        run.assert_awaited_once()


async def test_check_now_returns_400_when_no_thesis(client, auth_headers, db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.commit()

    response = await client.post(
        f"/api/monitoring/holdings/{holding.id}/check-now",
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "No active thesis"


async def test_check_now_requires_auth(client, db):
    fake_id = uuid.uuid4()
    response = await client.post(f"/api/monitoring/holdings/{fake_id}/check-now")
    assert response.status_code in (401, 403)


async def test_run_check_now_returns_created_event_ids(db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        must_remain_true="Revenue keeps growing.",
        what_would_change_my_mind="A major revenue miss.",
        confidence="high",
        review_cadence_days=7,
        interpretation={
            "watch_hints": [
                {"kind": "price_move_pct", "threshold": 10.0, "rationale": "Large moves."}
            ]
        },
        source="ai_assisted",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(current_price=120.0)
    classification = type(
        "Classification", (), {"severity": "warning", "analysis": "Price moved."}
    )()

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ):
        with patch(
            "app.services.monitoring_pipeline.classify_event",
            new_callable=AsyncMock,
            return_value=classification,
        ):
            result = await run_check_now(holding, thesis, db)

    assert result.status == "completed"
    assert result.events_created == len(result.created_event_ids)
    assert result.created_event_ids
    assert all(event_id is not None for event_id in result.created_event_ids)


async def test_all_sources_unavailable_records_a_finished_failed_check(db, test_user):
    holding = Holding(
        user_id=test_user.id, ticker="NOW", name="ServiceNow",
        quantity=1, average_cost_basis=100,
    )
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=test_user.id, holding_id=holding.id, status="active",
        why_own_it="Subscription revenue grows.", source="user",
    )
    db.add(thesis)
    await db.commit()
    thesis_id = thesis.id

    with (
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", side_effect=TimeoutError),
        patch("app.services.monitoring_sources.get_recent_form4_transactions", side_effect=TimeoutError),
        patch("app.services.monitoring_sources.collect_news_evidence", side_effect=TimeoutError),
    ):
        result = await run_check_now(holding, thesis, db, send_alerts=False)

    assert result.status == "no_data"
    coverage = (await db.execute(select(CoveragePass).where(CoveragePass.thesis_id == thesis_id))).scalar_one()
    assert coverage.finished_at is not None
    assert coverage.payload["status"] == "unavailable"
    assert coverage.payload["error"] == "No evidence sources were available."
    await db.refresh(holding)
    assert holding.last_monitored_at is None


@pytest.mark.parametrize(
    ("send_alerts", "expected_calls"),
    [(True, 1), (False, 0)],
)
async def test_run_check_now_respects_alert_dispatch_mode(
    db, test_user, send_alerts, expected_calls
):
    test_user.preferences = {
        **(test_user.preferences or {}),
        "email_enabled": True,
        "notification_sensitivity": "all",
    }
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        must_remain_true="Revenue keeps growing.",
        what_would_change_my_mind="A major revenue miss.",
        confidence="high",
        review_cadence_days=7,
        interpretation={
            "watch_hints": [
                {"kind": "price_move_pct", "threshold": 10.0, "rationale": "Large moves."}
            ]
        },
        source="ai_assisted",
    )
    db.add(thesis)
    await db.commit()

    classification = type(
        "Classification",
        (),
        {
            "severity": "thesis_breaking",
            "analysis": "Revenue missed the floor.",
            "direction": "threatens",
        },
    )()

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=_make_company_data(current_price=120.0),
    ), patch(
        "app.services.monitoring_pipeline.classify_event",
        new_callable=AsyncMock,
        return_value=classification,
    ), patch(
        "app.services.email.send_thesis_break_email",
        new_callable=AsyncMock,
        return_value=True,
    ) as send_email:
        result = await run_check_now(holding, thesis, db, send_alerts=send_alerts)

    assert result.status == "completed"
    assert send_email.await_count == expected_calls
    outbox = (await db.scalars(select(EmailOutbox))).all()
    assert len(outbox) == expected_calls
    if expected_calls:
        assert send_email.await_args.args[0] == test_user.email
        assert send_email.await_args.kwargs["idempotency_key"] == f"monitoring:{result.created_event_ids[0]}"
        assert outbox[0].event_id == result.created_event_ids[0]
        assert outbox[0].status == "sent"
        assert result.email_sent is True
    else:
        assert result.email_sent is None


async def test_run_check_now_uses_broader_current_transcript_window(db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AAPL",
        name="Apple",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Strong ecosystem.",
        confidence="high",
        review_cadence_days=7,
        interpretation={"watch_hints": []},
        source="user",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(current_price=120.0)
    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.monitoring_sources.generate_monitoring_candidates",
        return_value=[],
    ) as mock_generate, patch(
        "app.services.check_now.load_active_decomposition",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "app.services.monitoring_sources.collect_news_evidence",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "app.services.check_now.filter_candidates",
        new_callable=AsyncMock,
        side_effect=lambda candidates, *args, **kwargs: candidates,
    ):
        result = await run_check_now(holding, thesis, db)

    assert result.status == "completed"
    assert mock_generate.call_args.kwargs["transcript_max_age_days"] == MAX_CURRENT_TRANSCRIPT_AGE_DAYS


@pytest.mark.parametrize("has_decomposition", [False, True])
async def test_run_check_now_only_uses_provisional_watches_before_decomposition(db, test_user, has_decomposition):
    from types import SimpleNamespace
    holding = Holding(
        user_id=test_user.id,
        ticker="HIMS",
        name="Hims & Hers Health",
        quantity=10,
        average_cost_basis=20,
        current_price=20,
        current_value=200,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="GLP-1 growth remains intact.",
        must_remain_true="Compounded GLP-1 stays available long enough for a replacement path.",
        what_would_change_my_mind="FDA restricts compounded GLP-1 without a replacement path.",
        confidence="high",
        review_cadence_days=7,
        interpretation={
            "watch_hints": [
                {
                    "kind": "news_watch",
                    "watch_for": "the FDA restricts compounded GLP-1 and the company fails to present a credible replacement path by next earnings",
                    "direction": "threatens",
                    "rationale": "This would hit the main growth driver.",
                }
            ]
        },
        source="ai_assisted",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(ticker="HIMS", current_price=20.0)
    news_candidate = {
        "event_type": "news_or_earnings_candidate",
        "description": "FDA restricts compounded GLP-1 access",
        "evidence": {"headline": "FDA restricts compounded GLP-1 access", "summary": "Company has not outlined a replacement path."},
    }
    captured = {}

    async def _capture_news_watches(candidates, news_watches):
        captured["watches"] = news_watches
        return {}

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.check_now.load_active_decomposition",
        new_callable=AsyncMock,
        return_value=SimpleNamespace(claims=[]) if has_decomposition else None,
    ), patch(
        "app.services.monitoring_sources.collect_news_evidence",
        new_callable=AsyncMock,
        return_value=[news_candidate],
    ), patch(
        "app.services.check_now.match_thesis_news_watches",
        new=_capture_news_watches,
    ), patch(
        "app.services.check_now.filter_candidates",
        new_callable=AsyncMock,
        side_effect=lambda candidates, *args, **kwargs: candidates,
    ), patch(
        "app.services.check_now.classify_candidates_for_thesis",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "app.services.check_now.persist_classified_candidates",
        new_callable=AsyncMock,
        return_value=[],
    ):
        result = await run_check_now(holding, thesis, db)

    assert result.status == "completed"
    if has_decomposition:
        assert not captured["watches"]
        return
    assert len(captured["watches"]) == 1
    assert captured["watches"][0].signal_id is None
    assert "compounded GLP-1" in captured["watches"][0].watch_for


async def test_run_check_now_skips_unlinked_analyst_revision_and_unlinked_earnings_surprises(db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="NVDA",
        name="NVIDIA",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="Data center demand stays strong.",
        must_remain_true="Revenue growth stays high.",
        what_would_change_my_mind="Demand rolls over.",
        confidence="high",
        review_cadence_days=7,
        interpretation={"watch_hints": []},
        source="user",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(ticker="NVDA", current_price=120.0)
    candidates = [
        {
            "event_type": "earnings_surprise",
            "description": "Recent earnings surprise was -15.1%.",
            "evidence": {"recent_earnings_surprise_pct": -15.1},
        },
        {
            "event_type": "earnings_surprise",
            "description": "Recent earnings surprise was 5.6%.",
            "evidence": {"recent_earnings_surprise_pct": 5.6},
        },
        {
            "event_type": "analyst_revision",
            "description": "10 net analyst upgrades in the past 30 days.",
            "evidence": {"analyst_revision_id": "NVDA", "net_changes_30d": 10},
        },
    ]

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.monitoring_sources.generate_monitoring_candidates",
        return_value=candidates,
    ), patch(
        "app.services.check_now.load_active_decomposition",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "app.services.monitoring_sources.collect_news_evidence",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "app.services.check_now.filter_candidates",
        new_callable=AsyncMock,
        side_effect=lambda candidates, *args, **kwargs: candidates,
    ):
        result = await run_check_now(holding, thesis, db)

    assert result.status == "completed"
    assert result.events_created == 0

    events = (await db.execute(MonitoringEvent.__table__.select())).all()
    assert events == []


async def test_run_check_now_skips_unlinked_neutral_news_like_candidates(db, test_user):
    holding = Holding(
        user_id=test_user.id,
        ticker="AMD",
        name="Advanced Micro Devices",
        quantity=10,
        average_cost_basis=100,
        current_price=100,
        current_value=1000,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="AI sentiment should keep helping the stock.",
        must_remain_true="The company stays in favorable AI conversations.",
        what_would_change_my_mind="The company falls out of favor.",
        confidence="medium",
        review_cadence_days=7,
        interpretation={"watch_hints": []},
        source="user",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(ticker="AMD", current_price=120.0)
    candidates = [
        {
            "event_type": "contract_renewal_update",
            "description": "A multi-stock roundup mentioned AMD alongside several unrelated companies.",
            "evidence": {
                "headline": "5 Stocks Investors Couldn't Stop Buzzing About This Week",
                "summary": "This roundup mentioned AMD among several names but did not tie it to a thesis signal.",
            },
        },
    ]

    classification = type("Classification", (), {"severity": "info", "analysis": "Generic mention only."})()

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.monitoring_sources.generate_monitoring_candidates",
        return_value=candidates,
    ), patch(
        "app.services.check_now.load_active_decomposition",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "app.services.monitoring_sources.collect_news_evidence",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "app.services.check_now.filter_candidates",
        new_callable=AsyncMock,
        side_effect=lambda candidates, *args, **kwargs: candidates,
    ), patch(
        "app.services.monitoring_pipeline.classify_event",
        new_callable=AsyncMock,
        return_value=classification,
    ):
        result = await run_check_now(holding, thesis, db)

    assert result.status == "completed"
    assert result.events_created == 0

    events = (await db.execute(MonitoringEvent.__table__.select())).all()
    assert events == []


async def test_check_now_records_gemini_failure_as_monitoring_gap(db, test_user):
    """The walkthrough on 2026-06-15 found Gemini 429s during check-now were
    silently swallowed — the user got thinner evidence with no visibility into
    why. Mirror the daily-job behavior: a Gemini failure during a user-
    initiated check writes a monitoring_gap row tagged with source='gemini_news'."""
    holding = Holding(
        user_id=test_user.id,
        ticker="NVDA",
        name="NVIDIA",
        sector="Technology",
        quantity=10,
        average_cost_basis=100.0,
        current_price=200.0,
        current_value=2000.0,
    )
    db.add(holding)
    await db.flush()

    thesis = Thesis(
        user_id=test_user.id,
        holding_id=holding.id,
        status="active",
        thesis_kind="company",
        why_own_it="AI GPU dominance.",
        confidence="high",
        review_cadence_days=7,
        interpretation={},
        source="user",
    )
    db.add(thesis)
    await db.commit()

    company_data = _make_company_data(ticker="NVDA", current_price=200.0)

    with patch(
        "app.services.monitoring_sources.fetch_company_data",
        new_callable=AsyncMock,
        return_value=company_data,
    ), patch(
        "app.services.check_now.load_active_decomposition",
        new_callable=AsyncMock,
        return_value=None,
    ), patch(
        "app.services.monitoring_sources.collect_news_evidence",
        new_callable=AsyncMock,
        side_effect=RuntimeError("429 RESOURCE_EXHAUSTED prepayment credits depleted"),
    ), patch(
        "app.services.check_now.match_thesis_news_watches",
        new_callable=AsyncMock,
        return_value={},
    ), patch(
        "app.services.check_now.filter_candidates",
        new_callable=AsyncMock,
        side_effect=lambda candidates, *args, **kwargs: candidates,
    ), patch(
        "app.services.check_now.classify_candidates_for_thesis",
        new_callable=AsyncMock,
        return_value=[],
    ), patch(
        "app.services.check_now.persist_classified_candidates",
        new_callable=AsyncMock,
        return_value=[],
    ):
        result = await run_check_now(holding, thesis, db)

    # check-now should not crash on a Gemini failure — it just loses that
    # candidate source.
    assert result.status == "completed"

    # A monitoring_gap row should now exist for this thesis with the right
    # source and a non-empty error message.
    gaps = (
        await db.execute(
            MonitoringGap.__table__.select().where(MonitoringGap.thesis_id == thesis.id)
        )
    ).all()
    assert len(gaps) == 1, f"Expected one gap row, got {len(gaps)}"
    gap = gaps[0]
    assert gap.source == "gemini_news"
    assert "RESOURCE_EXHAUSTED" in gap.error_message
    assert gap.run_id.startswith("check_now:")


@pytest.fixture
async def manual_case(db, test_user):
    holding = Holding(user_id=test_user.id, ticker="TEST", name="Test", quantity=1, average_cost_basis=10)
    db.add(holding)
    await db.flush()
    thesis = Thesis(user_id=test_user.id, holding_id=holding.id, status="active", why_own_it="Repeat orders.")
    db.add(thesis)
    await db.commit()
    return holding, thesis


async def test_manual_repeated_posts_share_durable_job_and_poll_time(client, auth_headers, db, manual_case):
    holding, thesis = manual_case
    url = f"/api/monitoring/holdings/{holding.id}/check-now"
    with patch("app.services.background_work.settings.run_work_inline", False):
        first = await client.post(url, headers=auth_headers)
        second = await client.post(url, headers=auth_headers)

    assert first.json() == second.json()
    assert first.json()["status"] == "running"
    job = (await db.scalars(select(BackgroundWork))).one()
    assert job.kind == "manual" and job.status == "pending"
    assert job.thesis_id == thesis.id and job.holding_id == holding.id
    assert job.created_at == datetime.fromisoformat(first.json()["started_at"])


@pytest.mark.parametrize("status", ["running", "no_data"])
async def test_manual_unfinished_pass_is_retried(client, auth_headers, db, manual_case, status):
    holding, _ = manual_case
    with patch("app.services.check_now.run_check_now", return_value=CheckNowResult(status=status)):
        response = await client.post(f"/api/monitoring/holdings/{holding.id}/check-now", headers=auth_headers)
    assert response.json()["status"] == "running"
    job = (await db.scalars(select(BackgroundWork))).one()
    assert job.status == "pending" and job.available_at > job.created_at
    assert job.attempts == (0 if status == "running" else 1)


async def test_manual_retry_skips_committed_pass_even_after_cooldown(db, manual_case, job_session_factory):
    holding, thesis = manual_case
    requested_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.add(CoveragePass(
        thesis_id=thesis.id, holding_id=holding.id, run_id="check_now:before_crash", triggered_by="check_now",
        started_at=requested_at, finished_at=requested_at + timedelta(minutes=1), payload={"status": "partial"},
    ))
    await db.commit()

    with patch("app.services.check_now.run_check_now") as check:
        await run_check_now_background(
            thesis.user_id, holding.id, thesis.id, session_factory=job_session_factory, requested_at=requested_at,
        )
    check.assert_not_awaited()


async def test_manual_worker_skips_stale_or_unowned_case(db, manual_case, job_session_factory):
    holding, thesis = manual_case
    thesis.case_changed_at = datetime.now(timezone.utc)
    await db.commit()
    with patch("app.services.check_now.run_check_now") as check:
        await run_check_now_background(thesis.user_id, holding.id, thesis.id, session_factory=job_session_factory)
        await run_check_now_background(
            uuid.uuid4(), holding.id, thesis.id, session_factory=job_session_factory, revision=thesis.case_changed_at,
        )
    check.assert_not_awaited()

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from app.models.background_work import BackgroundWork
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.services.check_now import run_historical_audit
from app.services.noise_filter import PrioritySuppressionResult


def test_thesis_has_historical_audit_columns():
    t = Thesis.__table__
    assert "historical_audit_status" in t.c
    assert "historical_audit_results" in t.c


@pytest.mark.asyncio
async def test_run_historical_audit_sets_status_empty_when_no_classified():
    """Happy path with no surviving candidates: status goes pending → empty."""
    thesis_id = uuid.uuid4()

    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id
    mock_thesis.holding_id = uuid.uuid4()
    mock_thesis.interpretation = {}
    mock_thesis.user_id = uuid.uuid4()
    mock_thesis.created_at = datetime.now(timezone.utc)

    mock_holding = MagicMock()
    mock_holding.id = mock_thesis.holding_id
    mock_holding.ticker = "AAPL"
    mock_holding.name = "Apple Inc"
    mock_holding.current_price = 150.0
    mock_holding.sector = "Tech"

    mock_company_data = MagicMock(provider_payload={}, earnings_calls=[], currency=None)
    mock_company_data.current_price = 155.0
    mock_company_data.news_items = []

    def execute_side_effect(query):
        result = MagicMock()
        query_text = str(query)
        result.scalar_one_or_none.return_value = mock_thesis if "FROM theses" in query_text else mock_holding
        return result

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=execute_side_effect)

    with (
        patch("app.services.monitoring_sources.fetch_company_data", return_value=mock_company_data),
        patch("app.services.monitoring_sources.generate_monitoring_candidates", return_value=[]),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[]),
        patch("app.services.monitoring_sources.build_edgar_candidates", return_value=[]),
        patch("app.services.check_now.load_active_decomposition", return_value=None),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
        patch("app.services.check_now.match_candidates_to_signals", return_value=[]),
        patch("app.services.check_now.apply_thesis_floor", return_value=[]),
        patch("app.services.check_now.build_claim_signal_lookup", return_value=({}, {})),
        patch("app.services.check_now.load_investor_profile", return_value=None),
        patch("app.services.check_now.extract_news_watches", return_value=[]),
        patch("app.services.check_now.extract_provisional_news_watches", return_value=[]),
        patch("app.services.check_now.match_thesis_news_watches", return_value=set()),
        patch("app.services.check_now.filter_candidates", return_value=[]),
        patch("app.services.check_now.classify_candidates_for_thesis", return_value=[]),
        patch(
            "app.services.check_now.apply_priority_suppression",
            return_value=PrioritySuppressionResult(classified=[], after_same_event_merge_count=0),
        ),
        patch("app.services.check_now.CoveragePassBuilder.persist", new_callable=AsyncMock) as mock_persist,
    ):
        from app.services.check_now import _run_historical_audit_with_session
        await _run_historical_audit_with_session(mock_db, thesis_id=thesis_id)

    assert mock_thesis.historical_audit_status == "empty"
    mock_db.commit.assert_called()
    mock_persist.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_historical_audit_sets_failed_on_exception():
    """Keep the failed status visible and signal the worker to retry."""
    thesis_id = uuid.uuid4()

    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id
    mock_thesis.holding_id = uuid.uuid4()

    mock_holding = MagicMock()
    mock_holding.ticker = "AAPL"
    mock_holding.name = "Apple Inc"
    mock_holding.current_price = 150.0

    def execute_side_effect(query):
        result = MagicMock()
        query_text = str(query)
        result.scalar_one_or_none.return_value = mock_thesis if "FROM theses" in query_text else mock_holding
        return result

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=execute_side_effect)

    with patch("app.services.check_now.load_active_decomposition", side_effect=RuntimeError("boom")):
        from app.services.check_now import _run_historical_audit_with_session
        with pytest.raises(RuntimeError, match="boom"):
            await _run_historical_audit_with_session(mock_db, thesis_id=thesis_id)

    assert mock_thesis.historical_audit_status == "failed"
    mock_db.commit.assert_called()


@pytest.mark.asyncio
async def test_run_historical_audit_marks_total_outage_failed_not_empty():
    thesis_id = uuid.uuid4()
    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id
    mock_thesis.holding_id = uuid.uuid4()
    mock_thesis.historical_audit_status = None
    mock_holding = MagicMock()
    mock_holding.ticker = "NOW"

    def execute_side_effect(query):
        result = MagicMock()
        result.scalar_one_or_none.return_value = (
            mock_thesis if "FROM theses" in str(query) else mock_holding
        )
        return result

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=execute_side_effect)

    with (
        patch("app.services.check_now.load_active_decomposition", return_value=None),
        patch("app.services.monitoring_sources.fetch_company_data", return_value=None),
        patch("app.services.monitoring_sources.get_recent_8k_filings", side_effect=TimeoutError),
        patch("app.services.monitoring_sources.collect_news_evidence", side_effect=TimeoutError),
        patch("app.services.monitoring_sources._record_gaps"),
        patch("app.services.check_now.CoveragePassBuilder.persist") as persist,
    ):
        from app.services.check_now import _run_historical_audit_with_session

        with pytest.raises(RuntimeError, match="No evidence sources"):
            await _run_historical_audit_with_session(mock_db, thesis_id=thesis_id)

    assert mock_thesis.historical_audit_status == "failed"
    persist.assert_awaited_once()


@pytest.fixture
async def audit_case(db, test_user):
    holding = Holding(user_id=test_user.id, ticker="TEST", name="Test", quantity=1, average_cost_basis=10)
    db.add(holding)
    await db.flush()
    thesis = Thesis(
        user_id=test_user.id, holding_id=holding.id, status="active", why_own_it="Repeat orders.",
        historical_audit_status="pending", case_changed_at=datetime.now(timezone.utc),
    )
    db.add(thesis)
    await db.commit()
    return thesis


@pytest.mark.parametrize("status", [None, "pending"])
async def test_historical_audit_endpoint_queues_missing_or_unfinished_work(client, db, audit_case, auth_headers, status):
    thesis = audit_case
    thesis.historical_audit_status = status
    await db.commit()
    with patch("app.services.check_now.run_historical_audit", new_callable=AsyncMock) as run:
        response = await client.get(f"/api/theses/{thesis.id}/historical-audit", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {"status": "pending", "results": None}
    job = (await db.scalars(select(BackgroundWork))).one()
    assert job.kind == "historical_audit" and job.status == "completed"
    assert job.thesis_id == thesis.id and job.revision == thesis.case_changed_at
    run.assert_awaited_once()
    assert run.await_args.args == (thesis.id,)
    assert run.await_args.kwargs["revision"] == thesis.case_changed_at


@pytest.mark.asyncio
async def test_historical_audit_recovers_pending_work_and_rejects_stale_revision(db, audit_case, job_session_factory):
    thesis = audit_case
    with (
        patch("app.services.check_now.settings.enable_first_pulse", True),
        patch("app.services.check_now.load_active_decomposition", side_effect=RuntimeError("outage")) as load,
    ):
        await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=None)
        load.assert_not_awaited()
        with pytest.raises(RuntimeError, match="outage"):
            await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=thesis.case_changed_at)
    await db.refresh(thesis)
    assert thesis.historical_audit_status == "failed"


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("completed_status", ["ready", "partial", "empty"])
async def test_run_historical_audit_skips_when_already_completed(
    db, audit_case, job_session_factory, completed_status, enabled,
):
    thesis = audit_case
    thesis.historical_audit_status = completed_status
    await db.commit()
    with (
        patch("app.services.check_now.settings.enable_first_pulse", enabled),
        patch("app.services.check_now.collect_monitoring_sources") as collect,
    ):
        await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=thesis.case_changed_at)
    collect.assert_not_awaited()
    await db.refresh(thesis)
    assert thesis.historical_audit_status == completed_status


async def test_disabled_audit_ends_polling_only_for_the_requested_revision(db, audit_case, job_session_factory):
    thesis = audit_case
    with patch("app.services.check_now.settings.enable_first_pulse", False):
        await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=None)
        await db.refresh(thesis)
        assert thesis.historical_audit_status == "pending"
        await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=thesis.case_changed_at)
    await db.refresh(thesis)
    assert thesis.historical_audit_status == "failed"


async def test_audit_retries_if_reconfirmation_supersedes_snapshot(db, audit_case, job_session_factory):
    thesis = audit_case

    async def reconfirm(*, coverage, **kwargs):
        async with job_session_factory() as editor:
            await editor.execute(update(Thesis).where(Thesis.id == thesis.id).values(
                interpretation={"watch_hints": ["orders"]}, historical_audit_status=None,
            ))
            await editor.commit()
        coverage.record_source("edgar_8k", queried=True, candidates_returned=0)
        return None, []

    with (
        patch("app.services.check_now.settings.enable_first_pulse", True),
        patch("app.services.check_now.collect_monitoring_sources", side_effect=reconfirm),
        pytest.raises(RuntimeError, match="still unfinished"),
    ):
        await run_historical_audit(thesis.id, session_factory=job_session_factory, revision=thesis.case_changed_at)
    await db.refresh(thesis)
    assert thesis.historical_audit_status is None


@pytest.mark.asyncio
async def test_run_historical_audit_applies_thesis_relevance_filter_when_claims_exist():
    thesis_id = uuid.uuid4()

    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id
    mock_thesis.holding_id = uuid.uuid4()
    mock_thesis.interpretation = {}
    mock_thesis.user_id = uuid.uuid4()
    mock_thesis.created_at = datetime.now(timezone.utc)
    mock_thesis.why_own_it = "Services flywheel."

    mock_holding = MagicMock()
    mock_holding.id = mock_thesis.holding_id
    mock_holding.ticker = "AAPL"
    mock_holding.name = "Apple Inc"
    mock_holding.current_price = 150.0
    mock_holding.sector = "Tech"

    mock_company_data = MagicMock(provider_payload={}, earnings_calls=[], currency=None)
    mock_company_data.current_price = 155.0
    mock_company_data.news_items = []

    def execute_side_effect(query):
        result = MagicMock()
        query_text = str(query)
        result.scalar_one_or_none.return_value = mock_thesis if "FROM theses" in query_text else mock_holding
        return result

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=execute_side_effect)

    candidate = {
        "event_type": "news_or_earnings_candidate",
        "description": "Apple Services article",
        "evidence": {"headline": "Apple Services article"},
    }
    fake_claim = MagicMock()
    fake_claim.id = uuid.uuid4()
    fake_claim.claim_text = "Services revenue grows"
    fake_claim.entities = []
    fake_decomposition = MagicMock()
    fake_decomposition.claims = [fake_claim]

    with (
        patch("app.services.monitoring_sources.fetch_company_data", return_value=mock_company_data),
        patch("app.services.monitoring_sources.generate_monitoring_candidates", return_value=[candidate]),
        patch("app.services.monitoring_sources.get_recent_8k_filings", return_value=[]),
        patch("app.services.monitoring_sources.build_edgar_candidates", return_value=[]),
        patch("app.services.check_now.load_active_decomposition", return_value=fake_decomposition),
        patch("app.services.monitoring_sources.collect_news_evidence", return_value=[]),
        patch("app.services.check_now.match_candidates_to_signals", side_effect=lambda candidates, claims: candidates),
        patch("app.services.check_now.enrich_candidates_with_embedding_matches", new_callable=AsyncMock, side_effect=lambda candidates, claims: candidates),
        patch("app.services.check_now.adjudicate_signal_matches", new_callable=AsyncMock, side_effect=lambda candidates, claims: candidates),
        patch("app.services.thesis_relevance_filter.filter_candidates_by_thesis_relevance", new_callable=AsyncMock, return_value=[] ) as mock_relevance,
        patch("app.services.check_now.apply_thesis_floor", return_value=[]),
        patch("app.services.check_now.build_claim_signal_lookup", return_value=({}, {})),
        patch("app.services.check_now.load_investor_profile", return_value=None),
        patch("app.services.check_now.extract_news_watches", return_value=[]),
        patch("app.services.check_now.extract_provisional_news_watches", return_value=[]),
        patch("app.services.check_now.match_thesis_news_watches", return_value=set()),
        patch("app.services.check_now.filter_candidates", return_value=[]),
        patch("app.services.check_now.classify_candidates_for_thesis", return_value=[]),
        patch(
            "app.services.check_now.apply_priority_suppression",
            return_value=PrioritySuppressionResult(classified=[], after_same_event_merge_count=0),
        ),
        patch("app.services.check_now.CoveragePassBuilder.persist", new_callable=AsyncMock),
    ):
        from app.services.check_now import _run_historical_audit_with_session

        await _run_historical_audit_with_session(mock_db, thesis_id=thesis_id)

    mock_relevance.assert_awaited_once()


@pytest.mark.asyncio
async def test_persist_historical_audit_state_retries_sqlite_lock_once():
    from app.services.check_now import _persist_historical_audit_state

    thesis_id = uuid.uuid4()
    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id

    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = mock_thesis

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(return_value=execute_result)
    mock_db.commit = AsyncMock(
        side_effect=[
            OperationalError("UPDATE theses", {}, Exception("database is locked")),
            None,
        ]
    )
    mock_db.rollback = AsyncMock()

    await _persist_historical_audit_state(
        mock_db,
        thesis_id=thesis_id,
        status="ready",
        results=[{"status": "warning"}],
    )

    assert mock_db.commit.await_count == 2
    mock_db.rollback.assert_awaited_once()
    assert mock_thesis.historical_audit_status == "ready"
    assert mock_thesis.historical_audit_results == [{"status": "warning"}]


@pytest.mark.asyncio
async def test_persist_historical_audit_state_raises_non_lock_operational_error():
    from app.services.check_now import _persist_historical_audit_state

    thesis_id = uuid.uuid4()
    mock_thesis = MagicMock()
    mock_thesis.id = thesis_id

    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = mock_thesis

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(return_value=execute_result)
    mock_db.commit = AsyncMock(
        side_effect=OperationalError("UPDATE theses", {}, Exception("no such table"))
    )
    mock_db.rollback = AsyncMock()

    with pytest.raises(OperationalError):
        await _persist_historical_audit_state(
            mock_db,
            thesis_id=thesis_id,
            status="failed",
        )

    mock_db.rollback.assert_awaited_once()


def test_serialise_audit_results_orders_by_severity_then_recency():
    """thesis_breaking comes before warning, newer dates before older."""
    from app.services.check_now import _serialise_audit_results

    mock_thesis = MagicMock()
    mock_thesis.why_own_it = "Revenue keeps compounding."

    classified = [
        ({"description": "old warning", "event_type": "gemini_news", "evidence": {"date": "2026-01-01", "claim_id": "claim-1"}}, "warning", ""),
        ({"description": "breaking", "event_type": "edgar", "evidence": {"filing_date": "2026-01-05", "signal_id": "signal-1"}}, "thesis_breaking", ""),
        ({"description": "new warning", "event_type": "gemini_news", "evidence": {"date": "2026-02-01", "claim_id": "claim-1"}}, "warning", ""),
    ]

    claim = MagicMock()
    claim.claim_text = "Revenue keeps growing."
    signal = MagicMock()
    signal.signal_label = "Revenue growth"

    results = _serialise_audit_results(
        classified,
        thesis=mock_thesis,
        investor_profile="thesis_driven",
        claims_by_id={"claim-1": claim},
        signals_by_id={"signal-1": signal},
    )

    assert results[0]["severity"] == "thesis_breaking"
    assert results[0]["signal_label"] == "Revenue growth"
    assert results[1]["severity"] == "warning"
    assert results[1]["event_date"] == "2026-02-01"  # newer warning first
    assert results[2]["severity"] == "warning"
    assert results[2]["event_date"] == "2026-01-01"


def test_serialise_audit_results_preserves_supportive_direction():
    from app.services.check_now import _serialise_audit_results

    thesis = MagicMock()
    thesis.why_own_it = "Subscription growth reflects durable enterprise demand."
    claim = MagicMock()
    claim.claim_text = "Subscription revenue keeps growing above 20%."
    candidate = {
        "description": "Shares fell, but subscription growth remains solid.",
        "event_type": "gemini_news",
        "evidence": {
            "date": "2026-07-14",
            "claim_id": "claim-1",
            "signal_direction": "supports",
        },
    }

    results = _serialise_audit_results(
        [(candidate, "warning", "The operating evidence supports the written case.")],
        thesis=thesis,
        investor_profile="thesis_driven",
        claims_by_id={"claim-1": claim},
        signals_by_id={},
    )

    assert results[0]["verdict"] == "supports"
    assert "This condition is holding up: Subscription revenue keeps growing above 20%." in results[0]["analysis"]
    assert "No action needed." in results[0]["analysis"]


def test_serialise_audit_results_drops_unlinked_info_noise():
    from app.services.check_now import _serialise_audit_results

    mock_thesis = MagicMock()
    mock_thesis.why_own_it = "Merchant and GMV growth stay healthy."

    classified = [
        ({"description": "generic analyst revision", "event_type": "analyst_revision", "evidence": {}}, "info", ""),
        ({"description": "merchant growth warning", "event_type": "gemini_news", "evidence": {"claim_id": "claim-1"}}, "warning", ""),
    ]

    claim = MagicMock()
    claim.claim_text = "Merchant growth does not stall for several quarters."

    results = _serialise_audit_results(
        classified,
        thesis=mock_thesis,
        investor_profile="thesis_driven",
        claims_by_id={"claim-1": claim},
        signals_by_id={},
    )

    assert len(results) == 1
    assert results[0]["description"] == "merchant growth warning"
    assert results[0]["claim_text"] == "Merchant growth does not stall for several quarters."


def test_serialise_audit_results_drops_unlinked_earnings_surprise():
    from app.services.check_now import _serialise_audit_results

    mock_thesis = MagicMock()
    mock_thesis.why_own_it = "Gaming revenue rebounds."

    classified = [
        (
            {
                "description": "Recent earnings surprise was 6.2%.",
                "event_type": "earnings_surprise",
                "evidence": {"recent_earnings_surprise_pct": 6.2},
            },
            "warning",
            "",
        )
    ]

    results = _serialise_audit_results(
        classified,
        thesis=mock_thesis,
        investor_profile="thesis_driven",
        claims_by_id={},
        signals_by_id={},
    )

    assert results == []


def test_serialise_audit_results_drops_unlinked_exec_change_8k_warning():
    from app.services.check_now import _serialise_audit_results

    mock_thesis = MagicMock()
    mock_thesis.why_own_it = "Services growth stays strong."

    classified = [
        (
            {
                "description": "SEC 8-K filed by AAPL: Executive Change (2026-04-20)",
                "event_type": "edgar_8k",
                "evidence": {"filing_date": "2026-04-20", "items": ["5.02"]},
            },
            "warning",
            "",
        )
    ]

    results = _serialise_audit_results(
        classified,
        thesis=mock_thesis,
        investor_profile="thesis_driven",
        claims_by_id={},
        signals_by_id={},
    )

    assert results == []


def test_build_coverage_gap_items_reports_uncovered_qualitative_signals():
    from app.services.check_now import _build_coverage_gap_items

    thesis = MagicMock()
    thesis.interpretation = {}
    active_signal = MagicMock()
    active_signal.id = "sig-1"
    active_signal.active = True
    active_signal.signal_type = "news_topic"
    active_signal.signal_label = "NVDA Blackwell product cycle deployment"

    gap_items = _build_coverage_gap_items(
        thesis=thesis,
        candidates=[],
        nw_matched={},
        signals_by_id={"sig-1": active_signal},
    )

    assert len(gap_items) == 1
    assert gap_items[0]["event_type"] == "coverage_gap"
    assert "coverage is still thin" in gap_items[0]["description"].lower()
    assert "Blackwell" in gap_items[0]["analysis"]


def test_build_coverage_gap_items_reports_inconclusive_candidates_when_nothing_classified():
    from app.services.check_now import _build_coverage_gap_items

    thesis = MagicMock()
    thesis.interpretation = {}
    active_signal = MagicMock()
    active_signal.id = "sig-1"
    active_signal.active = True
    active_signal.signal_type = "news_topic"
    active_signal.signal_label = "NVDA Blackwell product cycle deployment"

    gap_items = _build_coverage_gap_items(
        thesis=thesis,
        candidates=[
            {
                "event_type": "earnings_call_transcript",
                "description": "Blackwell deployment is on track.",
                "evidence": {"signal_id": "sig-1"},
            }
        ],
        nw_matched={},
        signals_by_id={"sig-1": active_signal},
    )

    assert len(gap_items) == 1
    assert gap_items[0]["event_type"] == "coverage_gap"
    assert "none was clear enough" in gap_items[0]["description"]


def test_build_coverage_gap_items_uses_provisional_watch_hints_when_no_active_decomposition():
    from app.services.check_now import _build_coverage_gap_items

    thesis = MagicMock()
    thesis.interpretation = {
        "watch_hints": [
            {
                "kind": "news_watch",
                "watch_for": "NVDA Blackwell product cycle deployment",
                "direction": "supports",
            }
        ]
    }

    gap_items = _build_coverage_gap_items(
        thesis=thesis,
        candidates=[],
        nw_matched={},
        signals_by_id={},
    )

    assert len(gap_items) == 1
    assert gap_items[0]["event_type"] == "coverage_gap"
    assert "Blackwell" in gap_items[0]["analysis"]
    # Once a decomposition exists, the absence of active topics is meaningful.
    assert not _build_coverage_gap_items(
        thesis=thesis, candidates=[], nw_matched={}, signals_by_id={}, has_decomposition=True,
    )

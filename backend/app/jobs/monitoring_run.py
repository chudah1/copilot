import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import load_only

from app.config import settings
from app.database import async_session
from app.models.coverage_pass import CoveragePass
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.models.monitoring_event import MonitoringEvent
from app.models.work_lease import WorkLease
from app.services.alerts import enqueue_monitoring_alert
from app.services.check_now import HoldingSnapshot
from app.services.monitoring_guard import ThesisSnapshot
from app.services.monitoring import check_metric_watch_hints
from app.services.market_data import CompanyData, shortlist_qualitative_candidates
from app.services.monitoring_sources import collect_monitoring_sources, fetch_monitoring_company
from app.services.valuation import apply_market_price, previous_market_price
from app.services.work_lease import acquire_lease
from app.services.noise_filter import (
    apply_priority_suppression,
    apply_thesis_floor,
    filter_candidates,
)
from app.services.monitoring_pipeline import (
    build_claim_signal_lookup,
    classify_candidates_for_thesis,
    expand_transcript_candidates_for_signals,
    extract_news_watches,
    load_investor_profile,
    match_thesis_news_watches,
    persist_classified_candidates,
    signal_search_descriptors_from_claims,
)
from app.services.evidence_chunking import best_effort_persist_candidate_evidence_chunks
from app.services.coverage import (
    STAGE_AFTER_CLASSIFICATION,
    STAGE_AFTER_EMBEDDING_ENRICH,
    STAGE_AFTER_LLM_ADJUDICATION,
    STAGE_AFTER_MATCH,
    STAGE_AFTER_NOISE_FILTER,
    STAGE_AFTER_RELEVANCE_FILTER,
    STAGE_AFTER_SAME_EVENT_MERGE,
    STAGE_AFTER_THESIS_FLOOR,
    STAGE_CANDIDATES_GENERATED,
    STAGE_EVENTS_PERSISTED,
    CoveragePassBuilder,
    persist_failed_pass,
)
from app.services.matching_session import matching_session
from app.services.signal_matching import (
    load_active_decomposition,
    adjudicate_signal_matches,
    enrich_candidates_with_embedding_matches,
    match_candidates_to_signals,
)
from app.services.thesis_relevance_filter import (
    apply_drop_thesis_floor,
    filter_candidates_by_thesis_relevance_with_drops,
)

logger = logging.getLogger(__name__)


def _extract_proxy_tickers(interpretation: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Extract proxy_signals from a thesis interpretation."""
    if not interpretation:
        return []
    signals = interpretation.get("proxy_signals", [])
    if not isinstance(signals, list):
        return []
    return [s for s in signals if isinstance(s, dict) and s.get("ticker")]


def _proxy_interpretation_for_metrics(
    interpretation: dict[str, Any] | None,
    proxy_signal: dict[str, Any],
) -> dict[str, Any] | None:
    if not interpretation:
        return None

    watch_hints = interpretation.get("watch_hints", [])
    if not isinstance(watch_hints, list):
        return None

    allowed_metrics = proxy_signal.get("allowed_metrics", [])
    if not isinstance(allowed_metrics, list) or not allowed_metrics:
        return None
    allowed_metric_set = {str(metric).strip() for metric in allowed_metrics if str(metric).strip()}

    filtered_hints: list[dict[str, Any]] = []
    for hint in watch_hints:
        if not isinstance(hint, dict):
            continue
        if hint.get("kind") != "metric_threshold":
            continue
        if hint.get("metric") not in allowed_metric_set:
            continue
        filtered_hints.append(hint)

    if not filtered_hints:
        return None
    return {"watch_hints": filtered_hints}


def _generate_proxy_candidates(
    proxy_data: CompanyData,
    proxy_signal: dict[str, Any],
    interpretation: dict[str, Any] | None,
    *,
    now: datetime,
) -> list[dict[str, Any]]:
    """Generate monitoring candidates from a proxy ticker's qualitative signals.

    Qualitative signals are always checked. Metric thresholds are checked only
    when the proxy explicitly declares those metrics as relevant, so we avoid
    blindly reusing parent-company thresholds across unrelated entities.
    """
    proxy_rationale = str(proxy_signal.get("rationale", "")).strip()
    proxy_signal_hint = str(proxy_signal.get("signal_hint", "")).strip()
    candidates = shortlist_qualitative_candidates(
        proxy_data.news_items,
        proxy_data.recent_earnings_surprise_pct,
        proxy_data.upcoming_earnings_date,
        getattr(proxy_data, "earnings_call", None),
        getattr(proxy_data, "earnings_calls", []),
        getattr(proxy_data, "insider_transactions", []),
        now=now,
        ticker=proxy_data.ticker,
    )

    proxy_market_values = {
        "revenue_growth_yoy": proxy_data.revenue_growth_yoy,
        "earnings_growth_yoy": proxy_data.earnings_growth_yoy,
        "pe_ratio": proxy_data.pe_ratio,
        "dividend_yield": proxy_data.dividend_yield,
    }
    proxy_market_values = {k: v for k, v in proxy_market_values.items() if v is not None}
    proxy_metric_interpretation = _proxy_interpretation_for_metrics(interpretation, proxy_signal)
    if proxy_metric_interpretation and proxy_market_values:
        for breach in check_metric_watch_hints(proxy_metric_interpretation, proxy_market_values):
            if breach.breached:
                candidates.append(
                    {
                        "event_type": "metric_threshold",
                        "description": (
                            f"Proxy metric breached: {proxy_data.ticker} {breach.metric} is "
                            f"{breach.actual_value} (expected {breach.operator} {breach.threshold})."
                        ),
                        "evidence": {
                            "metric": breach.metric,
                            "actual_value": breach.actual_value,
                            "operator": breach.operator,
                            "threshold": breach.threshold,
                            "rationale": breach.rationale,
                        },
                    }
                )

    # Tag each candidate as coming from a proxy ticker
    for candidate in candidates:
        candidate["description"] = (
            f"[Proxy: {proxy_data.ticker}] {candidate['description']}"
        )
        candidate["evidence"]["proxy_ticker"] = proxy_data.ticker
        candidate["evidence"]["proxy_rationale"] = proxy_rationale
        if proxy_signal_hint:
            candidate["evidence"]["proxy_signal_hint"] = proxy_signal_hint
    return candidates


@dataclass(frozen=True)
class MonitoringContext:
    thesis: ThesisSnapshot
    holding: HoldingSnapshot


def _daily_cases(*columns):
    return (
        select(*columns)
        .select_from(Thesis)
        .join(Holding, (Holding.id == Thesis.holding_id) & (Holding.user_id == Thesis.user_id))
        .where(Thesis.status.in_(("active", "needs_review")), Thesis.invalidated_at.is_(None))
    )


async def enqueue_daily_monitoring() -> dict:
    """Catch up an interrupted scan, then leave newly activated cases to first pulse."""
    from app.services.background_work import enqueue_daily_batch

    now = datetime.now(timezone.utc)
    period = now.date().isoformat()
    completed_key = f"daily-enqueued:{period}"
    query = _daily_cases(Thesis).options(
        load_only(Thesis.id, Thesis.user_id, Thesis.holding_id, Thesis.case_changed_at)
    ).order_by(Thesis.id).limit(100)
    eligible = 0
    cursor = None
    async with async_session() as db:
        if await db.get(WorkLease, completed_key) is not None:
            return {"period": period, "skipped": True}
        while True:
            page = query if cursor is None else query.where(Thesis.id > cursor)
            cases = list(await db.scalars(page))
            if not cases:
                # Mark completion only after the final committed page. Concurrent
                # scans and restarts share the same unique per-case daily keys.
                await acquire_lease(db, completed_key, now=now, ttl=timedelta(days=2))
                await db.commit()
                break
            cursor = cases[-1].id
            await enqueue_daily_batch(db, cases, period)
            await db.commit()
            eligible += len(cases)
    return {"period": period, "eligible": eligible}


def _session_factory(bind) -> async_sessionmaker:
    return async_sessionmaker(bind, class_=AsyncSession, expire_on_commit=False)


def _snapshot_holding(holding: Holding) -> HoldingSnapshot:
    return HoldingSnapshot(
        id=holding.id,
        user_id=holding.user_id,
        ticker=holding.ticker,
        name=holding.name,
        sector=holding.sector,
        quantity=float(holding.quantity),
        average_cost_basis=float(holding.average_cost_basis),
        current_price=previous_market_price(holding),
        current_value=float(holding.current_value) if holding.current_value is not None else None,
        currency=holding.currency,
    )


async def _process_monitoring_thesis(
    *,
    ctx: MonitoringContext,
    ticker_data: dict[str, CompanyData | None],
    session_factory: async_sessionmaker,
    coverage: CoveragePassBuilder,
    now: datetime,
) -> uuid.UUID | None:
    """Keep slow provider and classification work outside database transactions."""

    # Phase 1: prep reads (short session)
    async with session_factory() as prep_db:
        decomposition = await load_active_decomposition(prep_db, ctx.thesis.id)
        claims = decomposition.claims if decomposition else None
        claims_by_id, signals_by_id = build_claim_signal_lookup(claims)
        signal_labels_by_id = {
            signal_id: str(signal.signal_label or "")
            for signal_id, signal in signals_by_id.items()
        }
        investor_profile = await load_investor_profile(prep_db, ctx.thesis.user_id)

    signal_descriptors = signal_search_descriptors_from_claims(claims)
    company_data, candidates = await collect_monitoring_sources(
        holding=ctx.holding, thesis=ctx.thesis, previous_price=ctx.holding.current_price,
        signal_labels_by_id=signal_labels_by_id, signal_descriptors=signal_descriptors,
        coverage=coverage, session_factory=session_factory, now=now, ticker_data=ticker_data,
    )

    proxy_before = len(candidates)
    checked = failed = 0
    for proxy in _extract_proxy_tickers(ctx.thesis.interpretation):
        proxy_ticker = proxy["ticker"].upper()
        if proxy_ticker == ctx.holding.ticker.upper():
            continue
        proxy_data = await fetch_monitoring_company(proxy_ticker, ticker_data)
        if proxy_data is None:
            failed += 1
            continue
        try:
            async with asyncio.timeout(45):
                candidates.extend(await asyncio.to_thread(
                    _generate_proxy_candidates, proxy_data, proxy, ctx.thesis.interpretation, now=now,
                ))
            checked += 1
        except Exception:
            failed += 1
            logger.warning("Could not read proxy data for %s", proxy_ticker)
    if checked or failed:
        coverage.record_source(
            "proxy_tickers", candidates_returned=len(candidates) - proxy_before,
            error="Proxy data unavailable." if failed else None,
            details={"checked": checked, "failed": failed, "status": "partial"} if checked and failed else None,
        )
    if coverage.status == "unavailable":
        await persist_failed_pass(session_factory, coverage, "No evidence sources were available.", snapshot=ctx.thesis)
        return
    coverage.record_stage(STAGE_CANDIDATES_GENERATED, len(candidates))

    # Signal binding + adjudication (LLM, no session)
    candidates = match_candidates_to_signals(candidates, claims)
    coverage.record_stage(STAGE_AFTER_MATCH, len(candidates))
    candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
    coverage.record_stage(STAGE_AFTER_EMBEDDING_ENRICH, len(candidates))
    candidates = await adjudicate_signal_matches(candidates, claims)
    coverage.record_stage(STAGE_AFTER_LLM_ADJUDICATION, len(candidates))
    if claims:
        candidates, reviewed_but_dropped = await filter_candidates_by_thesis_relevance_with_drops(
            candidates,
            signal_descriptors=signal_descriptors,
            ticker=ctx.holding.ticker,
            why_own_it=ctx.thesis.why_own_it or "",
        )
        coverage.record_stage(STAGE_AFTER_RELEVANCE_FILTER, len(candidates))
        coverage.record_reviewed_but_dropped(
            apply_drop_thesis_floor(reviewed_but_dropped, ctx.thesis.case_changed_at or ctx.thesis.created_at, now=now)
        )
        candidates = match_candidates_to_signals(candidates, claims)
        candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
        candidates = await adjudicate_signal_matches(candidates, claims)

    # Thesis-floor drop — strict cutoff at the current revision (unlike check_now
    # which allows a 14-day lookback for first-pulse UX). The daily batch stays
    # strict so we don't resurface already-processed history to established users.
    candidates = apply_thesis_floor(candidates, ctx.thesis.case_changed_at or ctx.thesis.created_at)
    coverage.record_stage(STAGE_AFTER_THESIS_FLOOR, len(candidates))

    nw_matched = await match_thesis_news_watches(candidates, extract_news_watches(claims))
    candidates = await expand_transcript_candidates_for_signals(candidates, claims)

    # Phase 3: chunking + noise filter in a short session
    if candidates:
        async with session_factory() as filter_db:
            await best_effort_persist_candidate_evidence_chunks(
                filter_db,
                thesis=ctx.thesis,
                holding=ctx.holding,
                candidates=candidates,
            )
            candidates = await filter_candidates(
                candidates,
                ctx.holding.id,
                signals_by_id,
                filter_db,
                now=now,
                thesis=ctx.thesis,
            )
        coverage.record_stage(STAGE_AFTER_NOISE_FILTER, len(candidates))
    else:
        coverage.record_stage(STAGE_AFTER_NOISE_FILTER, 0)

    # Classification (LLM, no session)
    classified: list = []
    if candidates:
        classified = await classify_candidates_for_thesis(
            ctx.thesis,
            candidates,
            investor_profile=investor_profile,
            sector=ctx.holding.sector,
            ticker=ctx.holding.ticker,
            company_name=ctx.holding.name,
            nw_matched=nw_matched,
            diagnostics=coverage.classification,
        )
        coverage.record_stage(STAGE_AFTER_CLASSIFICATION, len(classified))
        suppression = await apply_priority_suppression(
            [(c, s) for c, s, _ in classified],
            holding_id=ctx.holding.id,
        )
        coverage.record_stage(STAGE_AFTER_SAME_EVENT_MERGE, suppression.after_same_event_merge_count)
        surviving_set = {id(c) for c, _ in suppression.classified}
        classified = [(c, s, a) for c, s, a in classified if id(c) in surviving_set]
    else:
        coverage.record_stage(STAGE_AFTER_CLASSIFICATION, 0)
        coverage.record_stage(STAGE_AFTER_SAME_EVENT_MERGE, 0)

    # Phase 4: write session (persist events + apply_market_price + refresh_health + commit)
    async with session_factory() as write_db:
        current = await ctx.thesis.lock_current(write_db, ctx.holding.id, statuses=("active", "needs_review"))
        if current is None:
            logger.info("Discarding superseded daily check for thesis %s", ctx.thesis.id)
            # A signal confirmation or map rebuild can change the interpretation
            # without changing the written-case revision. This job still owns
            # today's check in that case; don't acknowledge it without a receipt.
            same_revision = _daily_cases(Thesis.id).where(
                Thesis.id == ctx.thesis.id, Thesis.user_id == ctx.thesis.user_id,
                Thesis.holding_id == ctx.holding.id, Thesis.case_changed_at == ctx.thesis.case_changed_at,
            )
            if await write_db.scalar(same_revision) is not None:
                raise RuntimeError("Monitoring inputs changed during the daily check.")
            return
        live_thesis, live_holding = current

        if company_data and company_data.current_price is not None:
            await apply_market_price(
                live_holding,
                native_price=company_data.current_price,
                native_currency=getattr(company_data, "currency", None),
                now=now,
            )
        live_holding.last_monitored_at = now

        status_before = live_thesis.status
        created_event_ids: list = []
        persisted_events: list[MonitoringEvent] = []
        if classified:
            created_event_ids = await persist_classified_candidates(
                write_db,
                thesis=live_thesis,
                holding=live_holding,
                classified=classified,
                claims_by_id=claims_by_id,
                signals_by_id=signals_by_id,
                now=now,
                investor_profile=investor_profile,
                persisted_events_out=persisted_events,
            )
        coverage.record_stage(STAGE_EVENTS_PERSISTED, len(created_event_ids))
        coverage.record_events_persisted(len(created_event_ids), event_ids=created_event_ids)
        # The receipt is the retry checkpoint; commit it with the events and alert.
        await coverage.persist(write_db)

        outbox_id = await enqueue_monitoring_alert(
            write_db, thesis=live_thesis, holding=live_holding,
            status_before=status_before, persisted_events=persisted_events,
        )

        await write_db.commit()
        return outbox_id


async def _run_daily_case(ctx: MonitoringContext, session_factory, run_id: str, ticker_data: dict) -> str:
    coverage = CoveragePassBuilder(
        thesis_id=ctx.thesis.id, holding_id=ctx.holding.id,
        run_id=run_id, triggered_by="monitoring_run",
    )
    try:
        with matching_session():
            outbox_id = await _process_monitoring_thesis(
                ctx=ctx, ticker_data=ticker_data, session_factory=session_factory,
                coverage=coverage, now=coverage.started_at,
            )
    except Exception as exc:
        await persist_failed_pass(session_factory, coverage, f"Check failed ({type(exc).__name__}).", snapshot=ctx.thesis)
        raise

    # Phase 5: post-commit emails (no session held)
    # Immediate email is controlled only by newly persisted adverse evidence.
    # A derived score-band change must not bypass those evidence alert rules.
    if outbox_id is not None:
        from app.services.email_outbox import deliver_email

        await deliver_email(session_factory, outbox_id)
    return coverage.status


async def process_daily_monitoring(
    thesis_id: uuid.UUID, session_factory: async_sessionmaker, period: str, *, revision: datetime | None,
) -> None:
    """Rehydrate one queued case, skipping stale work and committed retries."""
    start = datetime.combine(date.fromisoformat(period), datetime.min.time(), tzinfo=timezone.utc)
    run_id = f"daily:{period}"
    if revision is not None and revision.tzinfo is None:
        revision = revision.replace(tzinfo=timezone.utc)
    async with session_factory() as db:
        row = (await db.execute(_daily_cases(Thesis, Holding).where(Thesis.id == thesis_id))).one_or_none()
        if row is None:
            return
        thesis, holding = row
        snapshot = ThesisSnapshot.capture(thesis)
        if snapshot.case_changed_at != revision:
            return

        # A late retry may cross midnight. Match its scheduled day explicitly,
        # but also recognise untagged direct/legacy runs started that UTC day.
        done = select(CoveragePass.id).where(
            CoveragePass.thesis_id == thesis_id, CoveragePass.holding_id == holding.id,
            CoveragePass.triggered_by == "monitoring_run", CoveragePass.finished_at.is_not(None),
            CoveragePass.payload["status"].as_string().in_(("complete", "partial")),
            CoveragePass.payload["error"].as_string().is_(None),
            or_(
                CoveragePass.run_id == run_id,
                and_(
                    ~CoveragePass.run_id.startswith("daily:"),
                    CoveragePass.started_at >= start, CoveragePass.started_at < start + timedelta(days=1),
                ),
            ),
        )
        if snapshot.case_changed_at is not None:
            done = done.where(CoveragePass.started_at >= snapshot.case_changed_at)
        if await db.scalar(done.limit(1)):
            return
        ctx = MonitoringContext(thesis=snapshot, holding=_snapshot_holding(holding))

    if await _run_daily_case(ctx, session_factory, run_id, {}) == "unavailable":
        raise RuntimeError("No evidence sources were available.")


async def run_monitoring():
    import time
    started = time.monotonic()
    run_id = str(uuid.uuid4())
    logger.info("Starting daily monitoring run run_id=%s", run_id)

    # Snapshot once. Start filings and news immediately for each holding,
    # instead of waiting for a portfolio-wide batch of company lookups.
    async with async_session() as prep_db:
        session_factory = _session_factory(prep_db.bind)
        result = await prep_db.execute(_daily_cases(Thesis, Holding))
        contexts = [
            MonitoringContext(
                thesis=ThesisSnapshot.capture(thesis), holding=_snapshot_holding(holding),
            )
            for thesis, holding in result.all()
        ]

    if settings.market_data_provider == "alpha_vantage" and not settings.alpha_vantage_api_key:
        logger.info("No Alpha Vantage key configured; using Yahoo for company data.")

    ticker_data: dict[str, CompanyData | None] = {}
    for ctx in contexts:
        try:
            await _run_daily_case(ctx, session_factory, run_id, ticker_data)
        except Exception:
            logger.exception("Monitoring failed for thesis %s", ctx.thesis.id)

    elapsed = time.monotonic() - started
    logger.info(
        "Daily monitoring run complete — %d theses processed in %.1fs",
        len(contexts),
        elapsed,
    )

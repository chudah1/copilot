from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.database import async_session
from app.models.holding import Holding
from app.models.coverage_pass import CoveragePass
from app.services.work_lease import acquire_lease, owns_lease, release_lease
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.services.alerts import enqueue_monitoring_alert
from app.services.monitoring_guard import MONITORABLE_THESIS_STATUSES, ThesisSnapshot, on_current_case
from app.services.pulse import latest_live_passes
from app.services.market_data import CompanyData
from app.services.valuation import apply_market_price, compute_pnl, previous_market_price, to_account_value
from app.services.monitoring import check_metric_watch_hints
from app.services.monitoring_sources import collect_monitoring_sources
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
    extract_provisional_news_watches,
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
    coverage_status,
    persist_failed_pass,
)
from app.services.matching_session import matching_session
from app.services.signal_matching import (
    adjudicate_signal_matches,
    build_evidence_summary,
    determine_verdict,
    enrich_candidates_with_embedding_matches,
    load_active_decomposition,
    match_candidates_to_signals,
)

logger = logging.getLogger(__name__)

RATE_LIMIT_HOURS = 4
INFLIGHT_CHECK_NOW_TTL = timedelta(minutes=10)
_SQLITE_LOCK_RETRY_ATTEMPTS = 3
_SQLITE_LOCK_RETRY_DELAY_SECONDS = 0.15


@dataclass
class MarketSnapshot:
    """Rich context returned even when no events fire."""
    current_price: float | None = None
    price_change_pct: float | None = None
    cost_basis: float | None = None
    pnl: float | None = None
    pnl_pct: float | None = None
    sector: str | None = None
    pe_ratio: float | None = None
    market_cap: float | None = None
    upcoming_earnings_date: datetime | None = None
    recent_news_count: int = 0
    watch_hints_ok: int = 0
    watch_hints_total: int = 0
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class CheckNowResult:
    status: str  # completed | rate_limited | no_data | already_checked | running
    events_created: int = 0
    next_available_at: datetime | None = None
    created_event_ids: list[uuid.UUID] = field(default_factory=list)
    snapshot: MarketSnapshot | None = None
    email_sent: bool | None = None  # None means no email was due.


@dataclass(frozen=True)
class HoldingSnapshot:
    id: uuid.UUID
    user_id: uuid.UUID
    ticker: str
    name: str | None
    sector: str | None
    quantity: float
    average_cost_basis: float
    current_price: float | None
    current_value: float | None
    currency: str | None


async def _build_snapshot(
    company_data: "CompanyData | None",
    holding: HoldingSnapshot,
    previous_price: float | None,
    interpretation: dict | None,
) -> MarketSnapshot:
    snapshot = MarketSnapshot()
    if company_data is None:
        return snapshot

    snapshot.current_price = company_data.current_price
    snapshot.sector = company_data.sector
    snapshot.pe_ratio = company_data.pe_ratio
    snapshot.market_cap = company_data.market_cap
    snapshot.upcoming_earnings_date = company_data.upcoming_earnings_date
    snapshot.recent_news_count = len(company_data.news_items)

    # Price change since last recorded price
    if company_data.current_price is not None and previous_price is not None and previous_price > 0:
        snapshot.price_change_pct = round(
            (company_data.current_price - previous_price) / previous_price * 100, 2
        )

    # P&L via the single valuation path: value the position in GBP (current_price
    # is native, cost basis is already GBP) and diff against cost.
    cost_basis = float(holding.average_cost_basis)  # GBP
    snapshot.cost_basis = cost_basis
    value_gbp = await to_account_value(
        holding.quantity,
        company_data.current_price,
        native_currency=getattr(company_data, "currency", None) or holding.currency,
        ticker=holding.ticker,
    )
    snapshot.pnl, snapshot.pnl_pct = compute_pnl(value_gbp, holding.quantity, cost_basis)

    # Watch hint status
    market_values = {
        "revenue_growth_yoy": company_data.revenue_growth_yoy,
        "earnings_growth_yoy": company_data.earnings_growth_yoy,
        "pe_ratio": company_data.pe_ratio,
        "dividend_yield": company_data.dividend_yield,
    }
    market_values = {k: v for k, v in market_values.items() if v is not None}
    hint_results = check_metric_watch_hints(interpretation, market_values)
    snapshot.watch_hints_total = len(hint_results)
    snapshot.watch_hints_ok = sum(1 for r in hint_results if not r.breached)

    return snapshot


def _session_factory_for(db: AsyncSession):
    bind = getattr(db, "bind", None)
    if bind is None:
        return async_session
    return async_sessionmaker(bind, class_=AsyncSession, expire_on_commit=False)


def _is_sqlite_locked_error(exc: Exception) -> bool:
    return "database is locked" in str(exc).lower()


async def _persist_historical_audit_state(
    db: AsyncSession,
    *,
    thesis_id: uuid.UUID,
    status: str,
    results: list[dict] | None | object = ...,
    snapshot: ThesisSnapshot | None = None,
    coverage: CoveragePassBuilder | None = None,
) -> bool:
    for attempt in range(_SQLITE_LOCK_RETRY_ATTEMPTS):
        query = select(Thesis).where(Thesis.id == thesis_id)
        if snapshot is not None:
            query = query.where(*snapshot.current_conditions()).execution_options(populate_existing=True).with_for_update()
        thesis = (await db.execute(query)).scalar_one_or_none()
        if thesis is None or (snapshot is not None and snapshot != ThesisSnapshot.capture(thesis)):
            await db.rollback()
            return False

        thesis.historical_audit_status = status
        if results is not ...:
            thesis.historical_audit_results = results

        try:
            if coverage is not None:
                await coverage.persist(db, error="No evidence sources were available." if status == "failed" else None)
            await db.commit()
            return True
        except OperationalError as exc:
            await db.rollback()
            if not _is_sqlite_locked_error(exc) or attempt == _SQLITE_LOCK_RETRY_ATTEMPTS - 1:
                raise
            await asyncio.sleep(_SQLITE_LOCK_RETRY_DELAY_SECONDS * (attempt + 1))


def _latest_successful_manual_check(thesis: Thesis | ThesisSnapshot):
    query = select(func.max(CoveragePass.finished_at)).where(
        CoveragePass.thesis_id == thesis.id,
        CoveragePass.triggered_by == "check_now",
        CoveragePass.payload["status"].as_string().in_(("complete", "partial")),
        CoveragePass.payload["error"].as_string().is_(None),
    )
    if thesis.case_changed_at is not None:
        query = query.where(CoveragePass.started_at >= thesis.case_changed_at)
    return query


async def next_check_available_at(
    db: AsyncSession, thesis: Thesis | ThesisSnapshot, *, now: datetime,
) -> datetime | None:
    """Only a completed manual check consumes the user's manual allowance."""
    query = _latest_successful_manual_check(thesis).where(
        CoveragePass.finished_at > now - timedelta(hours=RATE_LIMIT_HOURS),
    )
    last = await db.scalar(query)
    if last is None:
        return None
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last + timedelta(hours=RATE_LIMIT_HOURS)


async def run_check_now(
    holding: Holding,
    thesis: Thesis,
    db: AsyncSession,
    *,
    send_alerts: bool = True,
    trigger: Literal["check_now", "first_pulse", "post_earnings"] = "check_now",
    report_day: date | None = None,
) -> CheckNowResult:
    if (trigger == "post_earnings") != (report_day is not None):
        raise ValueError("Post-earnings checks require a report date")
    if (not thesis.is_current or thesis.user_id != holding.user_id or thesis.holding_id != holding.id
            or (trigger == "post_earnings" and thesis.status == "draft")):
        return CheckNowResult(status="no_data")
    holding_snapshot = HoldingSnapshot(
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
    thesis_snapshot = ThesisSnapshot.capture(thesis)
    session_factory = _session_factory_for(db)
    try:
        # Release any caller-owned transaction before the slow external work.
        await db.rollback()
    except Exception:
        logger.debug("Initial rollback before check-now had nothing to do", exc_info=True)

    now = datetime.now(timezone.utc)
    prefix = f"{trigger}:{report_day.isoformat()}" if report_day else trigger
    revision = thesis_snapshot.case_changed_at
    # First pulses and manual checks share a lease across processes. A manual
    # request still needs its own receipt if a first pulse won the race.
    lease_scope = "check_now" if trigger == "first_pulse" else prefix
    key = f"check:{thesis_snapshot.id}:{revision.isoformat() if revision else 'initial'}:{lease_scope}"
    async with session_factory() as lock_db:
        token = await acquire_lease(lock_db, key, now=now, ttl=INFLIGHT_CHECK_NOW_TTL)
        await lock_db.commit()
    if not token:
        return CheckNowResult(status="running")
    try:
        with matching_session():
            return await _run_claimed_check(holding_snapshot, thesis_snapshot, session_factory, now,
                                            key, token, trigger, prefix, send_alerts)
    finally:
        async with session_factory() as lock_db:
            await release_lease(lock_db, key, token)
            await lock_db.commit()


async def _run_claimed_check(
    holding_snapshot: HoldingSnapshot, thesis_snapshot: ThesisSnapshot, session_factory, now: datetime,
    key: str, token: str, trigger: str, prefix: str, send_alerts: bool,
) -> CheckNowResult:
    async with session_factory() as prep_db:
        if trigger == "check_now":
            next_available = await next_check_available_at(prep_db, thesis_snapshot, now=now)
            if next_available is not None:
                return CheckNowResult(status="rate_limited", next_available_at=next_available)
        else:
            done = select(CoveragePass.id).where(
                CoveragePass.thesis_id == thesis_snapshot.id,
                CoveragePass.triggered_by == trigger,
                CoveragePass.run_id.startswith(prefix + ":"),
                CoveragePass.finished_at.is_not(None),
                CoveragePass.payload["status"].as_string().in_(("complete", "partial")),
                CoveragePass.payload["error"].as_string().is_(None),
            )
            if thesis_snapshot.case_changed_at:
                done = done.where(CoveragePass.started_at >= thesis_snapshot.case_changed_at)
            if await prep_db.scalar(done.limit(1)):
                return CheckNowResult(status="already_checked")

        decomposition = await load_active_decomposition(prep_db, thesis_snapshot.id)
        claims = decomposition.claims if decomposition else None
        claims_by_id, signals_by_id = build_claim_signal_lookup(claims)
        signal_labels_by_id = {
            signal_id: str(signal.signal_label or "")
            for signal_id, signal in signals_by_id.items()
        }
        investor_profile = await load_investor_profile(prep_db, thesis_snapshot.user_id)

    check_run_id = f"{prefix}:{uuid.uuid4()}"
    coverage = CoveragePassBuilder(
        thesis_id=thesis_snapshot.id,
        holding_id=holding_snapshot.id,
        run_id=check_run_id,
        triggered_by=trigger,
    )

    coverage_committed = False
    try:
        signal_descriptors = signal_search_descriptors_from_claims(claims)
        company_data, candidates = await collect_monitoring_sources(
            holding=holding_snapshot, thesis=thesis_snapshot,
            previous_price=holding_snapshot.current_price,
            signal_labels_by_id=signal_labels_by_id, signal_descriptors=signal_descriptors,
            coverage=coverage, session_factory=session_factory, now=now,
        )
        if coverage.status == "unavailable":
            await persist_failed_pass(session_factory, coverage, "No evidence sources were available.", snapshot=thesis_snapshot)
            return CheckNowResult(status="no_data")
        coverage.record_stage(STAGE_CANDIDATES_GENERATED, len(candidates))
        candidates = match_candidates_to_signals(candidates, claims)
        coverage.record_stage(STAGE_AFTER_MATCH, len(candidates))

        # Semantic ranking layer: union embedding-based matches into the multi-
        # binding list so a candidate that didn't share words with the signal
        # label can still bind ("Pricing Dilemma" → "Services gross margin").
        # Falls back to word-overlap inside build_embedding_similarity if the
        # OpenAI embedding call fails, so this never makes the pipeline less
        # resilient than before.
        candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
        coverage.record_stage(STAGE_AFTER_EMBEDDING_ENRICH, len(candidates))
        # Adjudicate borderline embedding matches with a cheap LLM call so a
        # cosine-0.65 "maybe" becomes a concrete keep-or-drop with a real
        # confidence score the UI can show.
        candidates = await adjudicate_signal_matches(candidates, claims)
        coverage.record_stage(STAGE_AFTER_LLM_ADJUDICATION, len(candidates))
        case_started_at = thesis_snapshot.case_changed_at or thesis_snapshot.created_at

        # Thesis-aware relevance filter for news-style candidates. When Gemini
        # is up this trims polished noise (13F filings, fund-flow updates); when
        # Gemini is down it's the floor that keeps yfinance/AV news from
        # surfacing as info-tier noise. Cheap (Luna) per-candidate check
        # before the expensive severity classification downstream.
        if claims:
            from app.services.thesis_relevance_filter import (
                apply_drop_thesis_floor,
                filter_candidates_by_thesis_relevance_with_drops,
            )
            candidates, reviewed_but_dropped = await filter_candidates_by_thesis_relevance_with_drops(
                candidates,
                signal_descriptors=signal_descriptors,
                ticker=holding_snapshot.ticker,
                why_own_it=thesis_snapshot.why_own_it or "",
            )
            coverage.record_stage(STAGE_AFTER_RELEVANCE_FILTER, len(candidates))
            coverage.record_reviewed_but_dropped(
                apply_drop_thesis_floor(
                    reviewed_but_dropped,
                    case_started_at,
                    min_lookback_days=14,
                    now=now,
                )
            )
            # The relevance filter can attach matched signal labels after the first
            # binding pass. Re-run light signal enrichment so those new labels and
            # any semantic matches flow into multi-binding instead of getting lost.
            candidates = match_candidates_to_signals(candidates, claims)
            candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
            candidates = await adjudicate_signal_matches(candidates, claims)

        # Like a new case, a rewrite can still assess the last 14 days of
        # filings and news on demand. The daily batch keeps the strict floor.
        candidates = apply_thesis_floor(
            candidates,
            case_started_at,
            min_lookback_days=14,
            now=now,
        )
        coverage.record_stage(STAGE_AFTER_THESIS_FLOOR, len(candidates))

        snapshot = await _build_snapshot(
            company_data,
            holding_snapshot,
            holding_snapshot.current_price,
            thesis_snapshot.interpretation,
        ) if company_data is not None else None

        # Qualitative news_watch matching — BEFORE noise filtering, so a matched
        # news item is tagged (and survives minimum-relevance) and gets cooldown.
        news_watches = extract_news_watches(claims)
        if decomposition is None and not news_watches:
            news_watches = extract_provisional_news_watches(thesis_snapshot.interpretation)
        nw_matched = await match_thesis_news_watches(candidates, news_watches)

        # Per-active-signal transcript expansion: every active signal gets its
        # own transcript candidate seeded with claim + label + rationale,
        # pre-bound to the signal. This is the AMD-style segment-commentary
        # path Codex called out — previously only news_watch signals got
        # transcript candidates of their own, leaving revenue_growth /
        # earnings_growth / news_topic signals with effectively zero transcript
        # coverage even when relevant Q&A existed in the call.
        candidates = await expand_transcript_candidates_for_signals(candidates, claims)
        async with session_factory() as filter_db:
            await best_effort_persist_candidate_evidence_chunks(
                filter_db,
                thesis=thesis_snapshot,
                holding=holding_snapshot,
                candidates=candidates,
            )
            # Noise suppression: filter before classification (rules 1, 2, 4)
            candidates = await filter_candidates(
                candidates,
                holding_snapshot.id,
                signals_by_id,
                filter_db,
                now=now,
                thesis=thesis_snapshot,
            )
        coverage.record_stage(STAGE_AFTER_NOISE_FILTER, len(candidates))

        classified = await classify_candidates_for_thesis(
            thesis_snapshot,
            candidates,
            investor_profile=investor_profile,
            sector=holding_snapshot.sector,
            ticker=holding_snapshot.ticker,
            company_name=holding_snapshot.name,
            nw_matched=nw_matched,
            diagnostics=coverage.classification,
        )

        # Rule 3: Priority suppression (post-classification)
        coverage.record_stage(STAGE_AFTER_CLASSIFICATION, len(classified))
        suppression = await apply_priority_suppression(
            [(c, s) for c, s, _ in classified],
            holding_id=holding_snapshot.id,
        )
        coverage.record_stage(STAGE_AFTER_SAME_EVENT_MERGE, suppression.after_same_event_merge_count)
        surviving_set = {id(c) for c, _ in suppression.classified}
        classified = [(c, s, a) for c, s, a in classified if id(c) in surviving_set]

        async with session_factory() as write_db:
            if not await owns_lease(write_db, key, token, now=datetime.now(timezone.utc)):
                return CheckNowResult(status="no_data")
            statuses = ("active", "needs_review") if trigger == "post_earnings" else MONITORABLE_THESIS_STATUSES
            current = await thesis_snapshot.lock_current(write_db, holding_snapshot.id, statuses=statuses)
            if current is None:
                logger.info("Discarding superseded manual check for thesis %s", thesis_snapshot.id)
                return CheckNowResult(status="no_data")
            live_thesis, live_holding = current

            if company_data and company_data.current_price is not None:
                await apply_market_price(
                    live_holding,
                    native_price=company_data.current_price,
                    native_currency=getattr(company_data, "currency", None),
                    now=now,
                )

            # Record that we actually checked, even if the pass is quiet — this is what
            # lets the dashboard say "checked just now, all calm" truthfully.
            live_holding.last_monitored_at = now

            status_before = live_thesis.status
            persisted_events: list[MonitoringEvent] = []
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
            # The receipt and any events must become visible together.
            await coverage.persist(write_db)

            outbox_id = None
            if send_alerts:
                outbox_id = await enqueue_monitoring_alert(
                    write_db, thesis=live_thesis, holding=live_holding, status_before=status_before,
                    persisted_events=persisted_events, post_earnings=trigger == "post_earnings",
                )

            await write_db.commit()
        coverage_committed = True

        email_sent = None
        if outbox_id is not None:
            from app.services.email_outbox import deliver_email

            email_sent = await deliver_email(session_factory, outbox_id)

        return CheckNowResult(
            status="completed",
            events_created=len(created_event_ids),
            created_event_ids=created_event_ids,
            snapshot=snapshot,
            email_sent=email_sent,
        )
    except Exception as exc:
        logger.exception("check-now pipeline failed for %s", holding_snapshot.ticker)
        if not coverage_committed:
            await persist_failed_pass(session_factory, coverage, f"Check failed ({type(exc).__name__}).", snapshot=thesis_snapshot)
        raise


FIRST_PULSE_MAX_HOLDINGS = 5


async def _holdings_needing_first_pulse(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    holding_id: uuid.UUID | None,
    limit: int,
) -> list[tuple[Holding, Thesis]]:
    """Holdings that have a monitorable thesis but have never had a real
    monitoring pass yet (so the dashboard's 'all calm' has never actually been
    verified). Ordered by position size so the biggest bets get checked first."""
    event_exists = (
        select(MonitoringEvent.id)
        .where(
            MonitoringEvent.thesis_id == Thesis.id,
            MonitoringEvent.event_type != "monitoring_inactive",
            on_current_case(MonitoringEvent.created_at),
        )
        .correlate(Thesis)
        .exists()
    )
    query = (
        select(Holding, Thesis)
        .join(Thesis, Thesis.holding_id == Holding.id)
        .where(
            Holding.user_id == user_id,
            Thesis.user_id == user_id,
            Thesis.status.in_(MONITORABLE_THESIS_STATUSES),
            Thesis.invalidated_at.is_(None),
            ~event_exists,
        )
        .order_by(func.coalesce(Holding.current_value, 0).desc())
    )
    if holding_id is not None:
        query = query.where(Holding.id == holding_id)

    # A quiet check still counts. Apply the cap after excluding checked cases
    # so a large, already monitored position cannot starve an unchecked one.
    pairs = (await db.execute(query)).all()
    passes = await latest_live_passes(db, [thesis.id for _, thesis in pairs])
    return [
        (holding, thesis) for holding, thesis in pairs
        if not any(
            coverage_status(row.payload) in ("complete", "partial")
            for row in passes.get(thesis.id, {}).values()
        )
    ][:limit]


async def _queued_case(
    db: AsyncSession, user_id: uuid.UUID, holding_id: uuid.UUID,
    thesis_id: uuid.UUID, revision: datetime | None,
) -> tuple[Holding, Thesis] | None:
    """Never redirect queued work to a rewritten, replaced or transferred case."""
    query = (
        select(Holding, Thesis)
        .join(Thesis, Thesis.holding_id == Holding.id)
        .where(
            Holding.id == holding_id, Holding.user_id == user_id,
            Thesis.id == thesis_id, Thesis.user_id == user_id,
            Thesis.status.in_(MONITORABLE_THESIS_STATUSES),
            Thesis.invalidated_at.is_(None), Thesis.case_changed_at == revision,
        )
        .execution_options(populate_existing=True)
    )
    return (await db.execute(query)).tuples().one_or_none()


def _require_finished_check(result: CheckNowResult) -> None:
    # Busy leases and a total provider outage are not acknowledgements. A
    # replay after a successful commit may be rate-limited or already checked.
    if result.status == "running":
        from app.services.background_work import WorkBusy

        raise WorkBusy("Monitoring pass is already running")
    if result.status not in ("completed", "already_checked", "rate_limited"):
        raise RuntimeError(f"Monitoring pass did not finish: {result.status}")


async def _run_first_pulse_with_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    holding_id: uuid.UUID | None,
    limit: int,
    thesis_id: uuid.UUID | None = None,
    revision: datetime | None = None,
) -> int:
    pairs = await _holdings_needing_first_pulse(
        db, user_id=user_id, holding_id=holding_id, limit=limit
    )
    # run_check_now rolls back its caller's session, expiring ORM instances.
    targets = [
        (holding.id, thesis.id, revision if thesis_id is not None else thesis.case_changed_at)
        for holding, thesis in pairs if thesis_id is None or thesis.id == thesis_id
    ]
    checked = 0
    failure = None
    for target_id, case_id, expected_revision in targets:
        try:
            pair = await _queued_case(db, user_id, target_id, case_id, expected_revision)
            if pair is None:
                continue
            holding, thesis = pair
            result = await run_check_now(holding, thesis, db, send_alerts=False, trigger="first_pulse")
            _require_finished_check(result)
            checked += int(result.status == "completed")
        except Exception as exc:
            # Finish the batch before requesting a retry. Successful positions
            # will be excluded by their live receipts on the next attempt.
            await db.rollback()
            failure = exc
            logger.exception("First pulse: check failed for holding %s", target_id)
    if failure is not None:
        raise failure
    return checked


async def run_first_pulse(
    user_id: uuid.UUID,
    holding_id: uuid.UUID | None = None,
    *,
    limit: int = FIRST_PULSE_MAX_HOLDINGS,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    thesis_id: uuid.UUID | None = None,
    revision: datetime | None = None,
) -> None:
    """Check newly monitorable holdings; let the worker retry unfinished work."""
    if not settings.enable_first_pulse:
        return

    async with (session_factory or async_session)() as db:
        await _run_first_pulse_with_session(
            db, user_id=user_id, holding_id=holding_id, limit=limit,
            thesis_id=thesis_id, revision=revision,
        )


async def run_check_now_background(
    user_id: uuid.UUID,
    holding_id: uuid.UUID,
    thesis_id: uuid.UUID,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    revision: datetime | None = None,
    requested_at: datetime | None = None,
) -> None:
    """Run a queued manual check, including crash recovery after a committed pass."""
    async with (session_factory or async_session)() as db:
        pair = await _queued_case(db, user_id, holding_id, thesis_id, revision)
        if pair is None:
            return
        holding, thesis = pair
        if requested_at is not None:
            # The worker could be recovering after the four-hour cooldown.
            receipt = _latest_successful_manual_check(thesis).where(CoveragePass.finished_at >= requested_at)
            if await db.scalar(receipt) is not None:
                return
        _require_finished_check(await run_check_now(holding, thesis, db))


HISTORICAL_AUDIT_LOOKBACK_DAYS = 90


def _description_fingerprint(description: str) -> frozenset[str]:
    """Return a bag-of-significant-words for near-duplicate detection."""
    stop = {"the", "a", "an", "and", "or", "of", "in", "to", "for", "is", "it",
            "at", "by", "on", "as", "with", "its", "that", "this", "was", "are"}
    words = {w.lower().strip(".,;:") for w in description.split() if len(w) > 3}
    return frozenset(words - stop)


def _serialise_audit_results(
    classified: list[tuple],
    *,
    thesis: Thesis,
    investor_profile: str | None,
    claims_by_id: dict[str, object],
    signals_by_id: dict[str, object],
) -> list[dict]:
    """Convert classified candidates into a signal-aware historical audit payload."""
    SEVERITY_ORDER = {"thesis_breaking": 0, "warning": 1, "info": 2}
    results = []
    for candidate, severity, _analysis in classified:
        evidence = candidate.get("evidence") or {}
        evidence_signal_id = evidence.get("signal_id")
        evidence_claim_id = evidence.get("claim_id")
        claim_obj = claims_by_id.get(evidence_claim_id) if evidence_claim_id else None
        signal_obj = signals_by_id.get(evidence_signal_id) if evidence_signal_id else None

        # A 90-day "value from day one" pass should surface either:
        # - events tied to a specific claim/signal, or
        # - stronger warnings/breaks that would have mattered anyway.
        # Generic info-only rows (e.g. broad analyst sentiment with no thesis link)
        # make the feature look busier than it really is.
        if claim_obj is None and signal_obj is None:
            if candidate.get("event_type") == "earnings_surprise":
                continue
            if (
                candidate.get("event_type") == "edgar_8k"
                and severity == "warning"
                and {str(item) for item in (evidence.get("items") or [])} <= {"5.02"}
            ):
                continue
            if (
                severity == "info"
                and candidate.get("event_type") in {"news_or_earnings_candidate", "product_ramp_update", "contract_renewal_update", "funding_condition_update", "margin_pressure_update", "customer_capex_signal", "gemini_news", "news_keyword_match"}
            ):
                continue
            if severity == "info":
                continue

        raw_date = (
            evidence.get("date")
            or evidence.get("filing_date")
            or evidence.get("event_date")
        )
        event_date = str(raw_date)[:10] if raw_date else None
        claim_text = getattr(claim_obj, "claim_text", None)
        signal_label = getattr(signal_obj, "signal_label", None)
        verdict = determine_verdict(severity, candidate)
        analysis = build_evidence_summary(
            candidate=candidate,
            claim_text=claim_text,
            signal_label=signal_label,
            why_own_it=thesis.why_own_it,
            severity=severity,
            verdict=verdict,
            investor_profile=investor_profile,
        )
        results.append({
            "description": candidate.get("description", ""),
            "severity": severity,
            "verdict": verdict,
            "event_type": candidate.get("event_type", ""),
            "event_date": event_date,
            "signal_label": signal_label,
            "claim_text": claim_text,
            "analysis": analysis,
            "evidence": evidence,
        })

    # Deduplicate: within the same event_type+week, drop lower-severity near-duplicates.
    # Two descriptions are considered duplicates when they share ≥60% of significant words.
    def _week_bucket(date_str: str | None) -> str:
        if not date_str:
            return "unknown"
        try:
            d = datetime.fromisoformat(date_str)
            return f"{d.isocalendar().year}-W{d.isocalendar().week:02d}"
        except ValueError:
            return "unknown"

    results.sort(key=lambda r: SEVERITY_ORDER.get(r["severity"], 3))
    seen: list[dict] = []
    for item in results:
        fp = _description_fingerprint(item["description"])
        bucket = (item["event_type"], _week_bucket(item.get("event_date")))
        duplicate = False
        for kept in seen:
            if (kept["event_type"], _week_bucket(kept.get("event_date"))) == bucket:
                kept_fp = _description_fingerprint(kept["description"])
                union = fp | kept_fp
                if union and len(fp & kept_fp) / len(union) >= 0.6:
                    duplicate = True
                    break
        if not duplicate:
            seen.append(item)

    def _safe_ts(date_str: str | None) -> float:
        if not date_str:
            return 0.0
        try:
            return datetime.fromisoformat(date_str).timestamp()
        except ValueError:
            return 0.0

    seen.sort(
        key=lambda r: (
            SEVERITY_ORDER.get(r["severity"], 3),
            -_safe_ts(r.get("event_date")),
        )
    )
    return seen


def _build_coverage_gap_items(
    *,
    thesis: Thesis,
    candidates: list[dict],
    nw_matched: dict[int, tuple[object, str, str]] | None,
    signals_by_id: dict[str, object],
    has_decomposition: bool = False,
) -> list[dict]:
    """Return an informational audit row when source coverage looks thin.

    This is intentionally conservative and only fires when a thesis has active
    qualitative signals but the 90-day pass surfaced no candidate tied to them.
    That lets the UI distinguish:
    - "No signal fired" from
    - "We do not yet have strong enough news/transcript coverage for this shape"
    """
    # This helper is called only when no classified result survived. If source
    # collection still produced candidates, saying "no signal fired" would be
    # stronger than the evidence allows: matching or classification may simply
    # have been inconclusive.
    if candidates:
        return [
            {
                "description": "The lookback found possible evidence, but none was clear enough to classify.",
                "severity": "info",
                "verdict": "neutral",
                "event_type": "coverage_gap",
                "event_date": None,
                "signal_label": None,
                "claim_text": None,
                "analysis": "Treat this as incomplete coverage, not proof that every part of the case held up.",
                "evidence": {"candidate_count": len(candidates)},
            }
        ]

    qualitative_types = {"news_topic", "transcript_topic", "news_watch"}
    active_qualitative = [
        sig
        for sig in signals_by_id.values()
        if getattr(sig, "active", False) and getattr(sig, "signal_type", None) in qualitative_types
    ]
    provisional_labels: list[str] = []
    if not active_qualitative:
        if has_decomposition:
            return []
        watch_hints = (thesis.interpretation or {}).get("watch_hints")
        if isinstance(watch_hints, list):
            provisional_labels = [
                str(hint.get("label") or hint.get("watch_for") or "").strip()
                for hint in watch_hints
                if isinstance(hint, dict) and hint.get("kind") == "news_watch"
            ]
            provisional_labels = [label for label in provisional_labels if label]
        if not provisional_labels:
            return []

    linked_signal_ids: set[str] = set()
    for candidate in candidates:
        evidence = candidate.get("evidence") or {}
        signal_id = evidence.get("signal_id")
        if signal_id:
            linked_signal_ids.add(str(signal_id))

    for watch, _severity, _reason in (nw_matched or {}).values():
        signal_id = getattr(watch, "signal_id", None)
        if signal_id:
            linked_signal_ids.add(str(signal_id))

    uncovered = [sig for sig in active_qualitative if str(sig.id) not in linked_signal_ids]
    if uncovered:
        labels = [
            getattr(sig, "signal_label", None) or getattr(sig, "signal_type", "qualitative signal")
            for sig in uncovered
        ]
    else:
        labels = provisional_labels
    if not labels:
        return []

    preview = ", ".join(labels[:2])
    if len(labels) > 2:
        preview = f"{preview}, and {len(labels) - 2} more"

    return [
        {
            "description": "Coverage is still thin for some active qualitative signals.",
            "severity": "info",
            "verdict": "neutral",
            "event_type": "coverage_gap",
            "event_date": None,
            "signal_label": None,
            "claim_text": None,
            "analysis": (
                "No active signal fired in the last 90 days, but this audit also did not surface "
                f"claim-linked news or transcript evidence for: {preview}."
            ),
            "evidence": {"uncovered_signal_labels": labels[:5]},
        }
    ]


def _audit_target(thesis_id: uuid.UUID, revision: datetime | None):
    return (
        Thesis.id == thesis_id, Thesis.case_changed_at == revision,
        Thesis.status.in_(MONITORABLE_THESIS_STATUSES), Thesis.invalidated_at.is_(None),
        or_(Thesis.historical_audit_status.is_(None), Thesis.historical_audit_status.in_(("pending", "failed"))),
    )


async def _run_historical_audit_with_session(
    db: AsyncSession,
    *,
    thesis_id: uuid.UUID,
    revision: datetime | None = None,
) -> None:
    thesis = (
        await db.execute(select(Thesis).where(*_audit_target(thesis_id, revision)))
    ).scalar_one_or_none()
    if thesis is None:
        return

    holding = (
        await db.execute(select(Holding).where(Holding.id == thesis.holding_id, Holding.user_id == thesis.user_id))
    ).scalar_one_or_none()
    if holding is None:
        return

    # The durable job lease controls recovery. An unrelated thesis update
    # must not keep a crashed audit stuck in "pending".
    snapshot = ThesisSnapshot.capture(thesis)
    if not await _persist_historical_audit_state(db, thesis_id=thesis_id, status="pending", snapshot=snapshot):
        return

    now = datetime.now(timezone.utc)
    # apply_thesis_floor uses floor = anchor - timedelta(days=1) internally.
    # Passing now - (LOOKBACK - 1) days gives an effective floor of now - LOOKBACK days.
    audit_floor_anchor = now - timedelta(days=HISTORICAL_AUDIT_LOOKBACK_DAYS - 1)

    unavailable_coverage = None
    try:
        decomposition = await load_active_decomposition(db, thesis.id)
        claims = decomposition.claims if decomposition else None
        claims_by_id, signals_by_id = build_claim_signal_lookup(claims)
        signal_labels_by_id = {
            signal_id: str(signal.signal_label or "")
            for signal_id, signal in signals_by_id.items()
        }
        coverage = CoveragePassBuilder(
            thesis_id=thesis.id, holding_id=holding.id,
            run_id=f"historical_audit:{uuid.uuid4()}", triggered_by="historical_audit",
        )
        signal_descriptors = signal_search_descriptors_from_claims(claims)
        _, candidates = await collect_monitoring_sources(
            holding=holding, thesis=thesis, previous_price=previous_market_price(holding),
            signal_labels_by_id=signal_labels_by_id, signal_descriptors=signal_descriptors,
            coverage=coverage, session_factory=_session_factory_for(db), now=now,
            lookback_days=HISTORICAL_AUDIT_LOOKBACK_DAYS,
        )
        if coverage.status == "unavailable":
            unavailable_coverage = coverage
            raise RuntimeError("No evidence sources were available for the historical audit.")

        coverage.record_stage(STAGE_CANDIDATES_GENERATED, len(candidates))
        candidates = match_candidates_to_signals(candidates, claims)
        coverage.record_stage(STAGE_AFTER_MATCH, len(candidates))
        candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
        coverage.record_stage(STAGE_AFTER_EMBEDDING_ENRICH, len(candidates))
        candidates = await adjudicate_signal_matches(candidates, claims)
        coverage.record_stage(STAGE_AFTER_LLM_ADJUDICATION, len(candidates))
        if claims:
            from app.services.thesis_relevance_filter import filter_candidates_by_thesis_relevance

            candidates = await filter_candidates_by_thesis_relevance(
                candidates,
                signal_descriptors=signal_descriptors,
                ticker=holding.ticker,
                why_own_it=thesis.why_own_it or "",
            )
            coverage.record_stage(STAGE_AFTER_RELEVANCE_FILTER, len(candidates))
            candidates = match_candidates_to_signals(candidates, claims)
            candidates = await enrich_candidates_with_embedding_matches(candidates, claims)
            candidates = await adjudicate_signal_matches(candidates, claims)
        candidates = apply_thesis_floor(candidates, audit_floor_anchor)
        coverage.record_stage(STAGE_AFTER_THESIS_FLOOR, len(candidates))

        investor_profile = await load_investor_profile(db, thesis.user_id)

        news_watches = extract_news_watches(claims)
        if decomposition is None and not news_watches:
            news_watches = extract_provisional_news_watches(thesis.interpretation)
        nw_matched = await match_thesis_news_watches(candidates, news_watches)
        candidates = await expand_transcript_candidates_for_signals(candidates, claims)
        await best_effort_persist_candidate_evidence_chunks(
            db, thesis=thesis, holding=holding, candidates=candidates
        )

        candidates = await filter_candidates(
            candidates, holding.id, signals_by_id, db, now=now, skip_cooldown=True, thesis=thesis,
        )
        coverage.record_stage(STAGE_AFTER_NOISE_FILTER, len(candidates))

        classified = await classify_candidates_for_thesis(
            thesis,
            candidates,
            investor_profile=investor_profile,
            sector=holding.sector,
            ticker=holding.ticker,
            company_name=holding.name,
            nw_matched=nw_matched,
            diagnostics=coverage.classification,
        )

        coverage.record_stage(STAGE_AFTER_CLASSIFICATION, len(classified))
        suppression = await apply_priority_suppression(
            [(c, s) for c, s, _ in classified],
            holding_id=holding.id,
            enable_same_event_judge=False,
            limit_info_news_per_signal=False,
        )
        coverage.record_stage(STAGE_AFTER_SAME_EVENT_MERGE, suppression.after_same_event_merge_count)
        surviving_set = {id(c) for c, _ in suppression.classified}
        classified = [(c, s, a) for c, s, a in classified if id(c) in surviving_set]
        coverage.record_stage(STAGE_EVENTS_PERSISTED, 0)
        coverage.record_events_persisted(0)
        results = _serialise_audit_results(
            classified,
            thesis=thesis,
            investor_profile=investor_profile,
            claims_by_id=claims_by_id,
            signals_by_id=signals_by_id,
        )
        if not results:
            results = _build_coverage_gap_items(
                thesis=thesis,
                has_decomposition=decomposition is not None,
                candidates=candidates,
                nw_matched=nw_matched,
                signals_by_id=signals_by_id,
            )

        await _persist_historical_audit_state(
            db,
            thesis_id=thesis_id,
            status="partial" if coverage.status == "partial" else ("ready" if results else "empty"),
            results=results,
            snapshot=snapshot,
            coverage=coverage,
        )

    except Exception:
        await db.rollback()
        if await _persist_historical_audit_state(
            db, thesis_id=thesis_id, status="failed", snapshot=snapshot,
            results=[] if unavailable_coverage is not None else ..., coverage=unavailable_coverage,
        ):
            raise  # The worker retries only if the case is still current.


async def run_historical_audit(
    thesis_id: uuid.UUID,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    revision: datetime | None = None,
) -> None:
    """Audit 90 days of evidence without publishing events to the live feed."""
    async with (session_factory or async_session)() as db:
        target = _audit_target(thesis_id, revision)
        if not settings.enable_first_pulse:
            # End polling even when the cost kill-switch is on. Never replace
            # an existing result or mark a newer case revision as failed.
            await db.execute(update(Thesis).where(*target).values(historical_audit_status="failed"))
            await db.commit()
            return
        with matching_session():
            await _run_historical_audit_with_session(db, thesis_id=thesis_id, revision=revision)
        # A confirmation can change the interpretation without changing the
        # case revision. Its enqueue shares our key, so a rejected stale write
        # must leave the job retryable unless a newer result has already landed.
        if await db.scalar(select(Thesis.id).where(*target)) is not None:
            raise RuntimeError("Historical audit is still unfinished for the current case.")

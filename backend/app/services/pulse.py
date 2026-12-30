import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.coverage_pass import CoveragePass
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.models.thesis_signal import ThesisSignal
from app.services.claim_review import ClaimCheckInState, compute_check_ins
from app.services.coverage import LIVE_TRIGGERS, coverage_status, successful_sources
from app.services.monitoring_guard import MONITORABLE_THESIS_STATUSES, on_current_case
from app.services.valuation import compute_pnl
from app.services.digest_schedule import next_run


@dataclass
class HoldingPulse:
    holding_id: uuid.UUID
    ticker: str
    name: str
    pulse_status: str  # intact | watch | review
    pulse_basis: str  # evidence | case_review | missing_case | none
    reason: str
    latest_event_summary: str | None
    days_since_thesis_update: int | None
    has_thesis: bool
    assumption_label: str | None = None
    latest_event_at: datetime | None = None
    urgency_score: int = 0
    pnl_pct: float | None = None
    last_checked_at: datetime | None = None
    recent_event_count: int = 0
    unresolved_event_count: int = 0
    # A successful search with no matches counts. A failed search doesn't.
    sources_count: int | None = None
    coverage_status: str | None = None
    last_check_now_at: datetime | None = None
    last_check_now_status: str | None = None
    last_check_now_events: int | None = None


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _to_float(value: Decimal | float | int | None) -> float | None:
    if value is None:
        return None
    return float(value)




def _days_since_update(updated_at: datetime | None, *, now: datetime) -> int | None:
    normalized = _normalize_datetime(updated_at)
    if normalized is None:
        return None
    return (now - normalized).days


def _compute_pnl_pct(holding: Holding) -> float | None:
    # Single valuation path. When there's no market value yet, fall back to cost
    # (0% P&L) rather than inventing a number.
    value = _to_float(holding.current_value)
    if value is None:
        return 0.0 if _to_float(holding.average_cost_basis) else None
    _, pnl_pct = compute_pnl(value, holding.quantity, holding.average_cost_basis)
    return pnl_pct


def _monitorability(thesis: Thesis) -> str | None:
    interpretation = thesis.interpretation or {}
    value = interpretation.get("monitorability")
    return value if isinstance(value, str) else None


def _stale_pressure(thesis: Thesis, *, days_since_update: int | None) -> tuple[str | None, str | None]:
    if days_since_update is None:
        return None, None

    cadence_days = max(thesis.review_cadence_days or 30, 14)
    monitorability = _monitorability(thesis)

    watch_threshold = max(cadence_days, 21)
    review_threshold = max(cadence_days * 3, 120)

    if thesis.confidence == "high":
        watch_threshold = max(watch_threshold - 7, 21)
        review_threshold = max(review_threshold - 14, 90)

    if monitorability == "low":
        watch_threshold = max(watch_threshold - 7, 14)
        review_threshold = max(review_threshold - 14, 75)

    if days_since_update >= review_threshold:
        return (
            "review",
            f"This thesis is {days_since_update} days old and far past its {cadence_days}-day review cadence.",
        )

    if days_since_update >= watch_threshold:
        overdue_days = max(days_since_update - cadence_days, 0)
        overdue_text = (
            f" and {overdue_days} days past its review cadence"
            if overdue_days > 0
            else ""
        )
        return (
            "watch",
            f"This thesis is {days_since_update} days old{overdue_text}.",
        )

    return None, None


def _urgency_score(*, pulse_status: str, recent_event_count: int, latest_event_at: datetime | None, days_since_update: int | None) -> int:
    score = {
        "review": 90,
        "watch": 55,
        "intact": 10,
    }.get(pulse_status, 0)

    if recent_event_count > 0:
        score += min(recent_event_count * 4, 12)

    normalized_event_at = _normalize_datetime(latest_event_at)
    if normalized_event_at is not None:
        event_age_days = max((datetime.now(timezone.utc) - normalized_event_at).days, 0)
        score += max(10 - min(event_age_days, 10), 0)

    if days_since_update is not None and days_since_update > 30:
        score += min((days_since_update - 30) // 15 + 1, 8)

    return score


def _normalize_assumption_label(label: str | None, *, ticker: str | None = None) -> str | None:
    if not isinstance(label, str):
        return None

    cleaned = " ".join(label.strip().split())
    if not cleaned:
        return None

    cleaned = re.sub(r"^(?:[A-Z0-9_.-]+:)+", "", cleaned).strip()

    lower_cleaned = cleaned.lower()
    for marker in ("news touches", "earnings touch", "event touches"):
        if lower_cleaned.startswith(marker):
            cleaned = cleaned[len(marker):].strip(" :'-\"")
            break

    if ticker:
        ticker_upper = ticker.strip().upper()
        if ticker_upper:
            cleaned = re.sub(
                rf"^(?:{re.escape(ticker_upper)}[\s:._-]+)+",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip()

    cleaned = cleaned.strip(" '\"")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.rstrip(".,;:-")

    return cleaned or None


def _event_assumption_label(
    event: MonitoringEvent,
    *,
    signal_labels: dict[uuid.UUID, str],
    ticker: str | None = None,
) -> str | None:
    if event.signal_id and event.signal_id in signal_labels:
        label = signal_labels[event.signal_id]
        normalized = _normalize_assumption_label(label, ticker=ticker)
        if normalized:
            return normalized

    raw_data = event.raw_data or {}
    if isinstance(raw_data, dict):
        raw_label = raw_data.get("signal_label")
        normalized = _normalize_assumption_label(raw_label, ticker=ticker)
        if normalized:
            return normalized

    normalized_title = _normalize_assumption_label(event.title, ticker=ticker)
    if normalized_title:
        return normalized_title

    return None


def _event_decision_summary(event: MonitoringEvent) -> str:
    for candidate in (event.ai_analysis, event.evidence_summary, event.summary):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return event.title.strip()


def _requires_decision(event: MonitoringEvent) -> bool:
    """Return whether an unreviewed event belongs in the decision inbox.

    Direction wins over headline severity: a warning-level article that
    supports the written case is evidence, but it is not an unresolved call.
    Legacy rows without a verdict retain the old severity fallback.
    """
    if event.verdict in {"supports", "neutral"}:
        return False
    return event.severity in {"warning", "thesis_breaking"}


def _unique_events(events: list[MonitoringEvent]) -> list[MonitoringEvent]:
    """Keep the database order while preventing duplicate claim-state events."""
    return list({event.id: event for event in events}.values())


def _events_from_states(
    states: list[ClaimCheckInState],
    *,
    pending_only: bool = False,
) -> list[MonitoringEvent]:
    selected = [state for state in states if state.needs_review] if pending_only else states
    return _unique_events([
        event
        for state in selected
        for event in state.threatens_events
    ])


async def latest_live_passes(
    db: AsyncSession, thesis_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, CoveragePass]]:
    """Keep the most recent completed manual and scheduled check per active thesis.

    An SEC-only poll or a historical lookback must not replace the live receipt.
    The manual receipt is also how the client observes a failed background task.
    """
    if not thesis_ids:
        return {}
    ranked = (
        select(
            CoveragePass.id,
            func.row_number().over(
                partition_by=(CoveragePass.thesis_id, CoveragePass.triggered_by),
                order_by=(CoveragePass.finished_at.desc(), CoveragePass.started_at.desc(), CoveragePass.id.desc()),
            ).label("rank"),
        )
        .join(Thesis, Thesis.id == CoveragePass.thesis_id)
        .where(
            CoveragePass.thesis_id.in_(thesis_ids),
            CoveragePass.triggered_by.in_(LIVE_TRIGGERS),
            CoveragePass.finished_at.is_not(None),
            on_current_case(CoveragePass.started_at),
        )
        .subquery()
    )
    rows = await db.scalars(
        select(CoveragePass).join(ranked, ranked.c.id == CoveragePass.id).where(ranked.c.rank == 1)
    )
    by_thesis: dict[uuid.UUID, dict[str, CoveragePass]] = {}
    for row in rows:
        by_thesis.setdefault(row.thesis_id, {})[row.triggered_by] = row
    return by_thesis


def latest_live_pass(passes_by_trigger: dict[str, CoveragePass]) -> CoveragePass | None:
    return max(passes_by_trigger.values(), key=lambda row: _normalize_datetime(row.finished_at), default=None)


def _combined_event_summary(
    events: list[MonitoringEvent],
    *,
    now: datetime,
    signal_labels: dict[uuid.UUID, str],
    ticker: str | None = None,
) -> str | None:
    if not events:
        return None
    if len(events) == 1:
        return _event_decision_summary(events[0])

    recent_cutoff = now - timedelta(hours=24)
    recent_batch = [
        e for e in events
        if e.created_at is not None and _normalize_datetime(e.created_at) >= recent_cutoff
    ]
    if len(recent_batch) < 2:
        return _event_decision_summary(events[0])

    labels: list[str] = []
    for event in recent_batch:
        label = (
            _event_assumption_label(event, signal_labels=signal_labels, ticker=ticker)
            or event.evidence_type
            or event.event_type
        )
        label = str(label).replace("_", " ").strip()
        if label and label not in labels:
            labels.append(label)

    if not labels:
        return events[0].summary

    preview = ", ".join(labels[:3])
    if len(labels) > 3:
        preview += ", and more"
    return f"{len(recent_batch)} new signals today: {preview}."


@dataclass
class PortfolioCases:
    """One user's cases, scoped to a single read. Never cached across requests."""
    user_id: uuid.UUID
    holdings: list[Holding]
    theses: dict[uuid.UUID, Thesis]
    stamp_floor: dict[uuid.UUID, datetime | None]
    check_ins: dict[uuid.UUID, list[ClaimCheckInState]]


async def load_portfolio_cases(
    db: AsyncSession, user_id: uuid.UUID, *, holding_id: uuid.UUID | None = None,
) -> PortfolioCases:
    query = select(Holding).where(Holding.user_id == user_id)
    if holding_id is not None:
        query = query.where(Holding.id == holding_id)
    holdings = list(await db.scalars(query.order_by(Holding.current_value.desc().nulls_last(), Holding.ticker.asc())))
    if not holdings:
        return PortfolioCases(user_id, [], {}, {}, {})

    holding_ids = [h.id for h in holdings]

    # Holding-level stamps predate per-thesis receipts. For a replacement
    # we can only trust a stamp from after the new thesis began.
    other = aliased(Thesis)
    has_other_case = select(other.id).where(
        other.holding_id == Thesis.holding_id, other.user_id == Thesis.user_id, other.id != Thesis.id,
    ).exists()
    theses_result = await db.execute(
        select(Thesis, has_other_case).where(
            Thesis.user_id == user_id,
            Thesis.holding_id.in_(holding_ids),
            Thesis.status.in_(MONITORABLE_THESIS_STATUSES),
            Thesis.invalidated_at.is_(None),
        ).order_by(Thesis.created_at.desc())
    )
    thesis_by_holding: dict[uuid.UUID, Thesis] = {}
    stamp_floor: dict[uuid.UUID, datetime | None] = {}
    for t, has_other in theses_result:
        thesis_by_holding.setdefault(t.holding_id, t)
        stamp_floor[t.id] = _normalize_datetime(t.case_changed_at or (t.created_at if has_other else None))
    check_ins = await compute_check_ins(db, thesis_by_holding.values())
    return PortfolioCases(user_id, holdings, thesis_by_holding, stamp_floor, check_ins)


async def compute_portfolio_pulse(user_id: uuid.UUID, db: AsyncSession) -> tuple[list[HoldingPulse], datetime]:
    return await pulse_for_cases(db, await load_portfolio_cases(db, user_id))


async def pulse_for_cases(db: AsyncSession, cases: PortfolioCases) -> tuple[list[HoldingPulse], datetime]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    if not cases.holdings:
        return [], next_run(datetime.now(timezone.utc))
    holdings, thesis_by_holding, stamp_floor = cases.holdings, cases.theses, cases.stamp_floor
    check_in_by_thesis = cases.check_ins
    active_thesis_ids = list(check_in_by_thesis)
    all_events: list[MonitoringEvent] = []
    for states in check_in_by_thesis.values():
        all_events.extend(
            event
            for state in states
            for event in state.supports_events + state.threatens_events + state.neutral_events
        )
    all_events = _unique_events(all_events)

    signal_ids = [event.signal_id for event in all_events if event.signal_id]
    signal_labels: dict[uuid.UUID, str] = {}
    if signal_ids:
        signals_result = await db.execute(
            select(ThesisSignal.id, ThesisSignal.signal_label).where(ThesisSignal.id.in_(signal_ids))
        )
        signal_labels = {
            signal_id: signal_label
            for signal_id, signal_label in signals_result.all()
            if isinstance(signal_label, str) and signal_label.strip()
        }

    pulses: list[HoldingPulse] = []
    now = datetime.now(timezone.utc)

    # Legacy fallback only: an inactive notice or a previous thesis's evidence
    # cannot establish that we checked the current reason.
    last_event_result = await db.execute(
        select(MonitoringEvent.thesis_id, func.max(MonitoringEvent.created_at).label("last_at"))
        .join(Thesis, Thesis.id == MonitoringEvent.thesis_id)
        .where(
            MonitoringEvent.thesis_id.in_(active_thesis_ids),
            MonitoringEvent.event_type != "monitoring_inactive",
            on_current_case(MonitoringEvent.created_at),
        )
        .group_by(MonitoringEvent.thesis_id)
    )
    last_checked_map: dict[uuid.UUID, datetime] = {
        row[0]: _normalize_datetime(row[1])
        for row in last_event_result.fetchall()
    }
    recent_passes = await latest_live_passes(db, active_thesis_ids)

    for holding in holdings:
        thesis = thesis_by_holding.get(holding.id)
        states = check_in_by_thesis.get(thesis.id, []) if thesis else []
        pending_states = [state for state in states if state.needs_review]
        current_threats = _events_from_states(states)
        pending_events = _events_from_states(states, pending_only=True)
        pressure_events = [event for event in current_threats if _requires_decision(event)]
        # Pending claim decisions may be triggered by four lower-severity
        # threats, so use all of that claim's evidence once its threshold trips.
        decision_events = pending_events if pending_states else pressure_events
        pending_decision_count = len(pending_states)
        recent_event_count = sum(
            1
            for event in decision_events
            if event.created_at is not None and _normalize_datetime(event.created_at) >= cutoff
        )

        # P&L percent
        pnl_pct = _compute_pnl_pct(holding)

        latest_event_at = _normalize_datetime(decision_events[0].created_at) if decision_events else None

        if not thesis:
            pulses.append(HoldingPulse(
                holding_id=holding.id,
                ticker=holding.ticker,
                name=holding.name,
                pulse_status="review",
                pulse_basis="missing_case",
                reason="No thesis — this position has no documented reason to exist.",
                latest_event_summary=None,
                days_since_thesis_update=None,
                has_thesis=False,
                latest_event_at=latest_event_at,
                urgency_score=100,
                pnl_pct=pnl_pct,
                last_checked_at=None,
                recent_event_count=recent_event_count,
                unresolved_event_count=0,
                sources_count=None,
            ))
            continue

        by_trigger = recent_passes.get(thesis.id, {})
        last_checked = _normalize_datetime(holding.last_monitored_at)
        floor = stamp_floor[thesis.id]
        if floor is not None and last_checked is not None and last_checked < floor:
            last_checked = None
        latest = latest_live_pass(by_trigger)
        manual = by_trigger.get("check_now")
        status = coverage_status(latest.payload) if latest else None
        if latest and status in ("complete", "partial"):
            last_checked = _normalize_datetime(latest.finished_at)
        last_checked = last_checked or last_checked_map.get(thesis.id)
        days_since_update = _days_since_update(thesis.updated_at, now=now)
        latest_summary = _combined_event_summary(
            decision_events,
            now=now,
            signal_labels=signal_labels,
            ticker=holding.ticker,
        )
        latest_assumption = (
            _event_assumption_label(
                decision_events[0],
                signal_labels=signal_labels,
                ticker=holding.ticker,
            )
            if decision_events
            else None
        )
        stale_status, stale_reason = _stale_pressure(thesis, days_since_update=days_since_update)

        if pending_states or thesis.status == "needs_review":
            pulse_status = "review"
            pulse_basis = "evidence"
            reason = latest_summary or (
                f"{latest_assumption} needs a decision."
                if latest_assumption
                else "Thesis needs review — something changed that matters."
            )
        elif pressure_events or stale_status in {"watch", "review"}:
            pulse_status = "watch" if pressure_events else stale_status or "watch"
            pulse_basis = "evidence" if pressure_events else "case_review"
            reason = latest_summary if pressure_events else stale_reason
            reason = reason or f"Thesis is {days_since_update} days old — consider reviewing."
        else:
            pulse_status = "intact"
            pulse_basis = "none"
            if status == "unavailable":
                reason = "We couldn’t complete the latest check. Try again later."
            elif status == "partial":
                reason = "Some sources were unavailable during the latest check."
            elif not last_checked:
                reason = "Waiting for the first check."
            else:
                reason = "We found nothing that needs a decision in the sources we checked."

        pulses.append(HoldingPulse(
            holding_id=holding.id,
            ticker=holding.ticker,
            name=holding.name,
            pulse_status=pulse_status,
            pulse_basis=pulse_basis,
            reason=reason,
            assumption_label=latest_assumption,
            latest_event_summary=latest_summary,
            days_since_thesis_update=days_since_update,
            has_thesis=True,
            latest_event_at=latest_event_at,
            urgency_score=_urgency_score(
                pulse_status=pulse_status,
                recent_event_count=recent_event_count,
                latest_event_at=latest_event_at,
                days_since_update=days_since_update,
            ),
            pnl_pct=pnl_pct,
            last_checked_at=last_checked,
            recent_event_count=recent_event_count,
            unresolved_event_count=pending_decision_count,
            sources_count=successful_sources(latest.payload) if latest else None,
            coverage_status=status,
            last_check_now_at=_normalize_datetime(manual.finished_at) if manual else None,
            last_check_now_status=coverage_status(manual.payload) if manual else None,
            last_check_now_events=manual.payload.get("events_persisted", 0) if manual else None,
        ))

    return pulses, next_run(datetime.now(timezone.utc))

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.monitoring_event import MonitoringEvent
from app.models.decision_snapshot import DecisionSnapshot
from app.models.thesis import Thesis
from app.models.thesis_claim import ThesisClaim
from app.models.thesis_decomposition import ThesisDecomposition
from app.models.thesis_entity import ThesisEntity
from app.models.thesis_review import ThesisReview
from app.models.thesis_signal import ThesisSignal
from app.services.conviction_log import EVIDENCE_REVIEWED, append_log_entry
from app.services.decision_mirror import _norm

logger = logging.getLogger(__name__)

VALID_REVIEW_ACTIONS = {
    "reaffirmed",
    "ignored",
    "lowered_confidence",
    "invalidated",
    "not_relevant",
}

IGNORE_ACTIONS = {"ignored", "not_relevant"}
SIGNAL_DECAY_THRESHOLD = 3


class StaleMonitoringReviewError(ValueError):
    """The event no longer describes the current reason for this position."""


def _lower_confidence(current: str) -> str:
    if current == "high":
        return "medium"
    if current == "medium":
        return "low"
    return "low"


async def _load_signal(db: AsyncSession, signal_id) -> ThesisSignal | None:
    if signal_id is None:
        return None
    result = await db.execute(
        select(ThesisSignal).where(ThesisSignal.id == signal_id)
    )
    return result.scalar_one_or_none()


def _default_invalidation_reason(event: MonitoringEvent, notes: str | None) -> str:
    return notes or f"Invalidated after reviewing monitoring event: {event.title}"


def _apply_review_action(
    *,
    thesis: Thesis,
    event: MonitoringEvent,
    action: str,
    notes: str | None,
    now: datetime,
) -> None:
    if action == "reaffirmed":
        if thesis.status == "invalidated":
            raise ValueError("Invalidated theses cannot be reaffirmed")
        thesis.status = "active"
        thesis.updated_at = now
        return

    if action in IGNORE_ACTIONS:
        # Removing one item is not a decision to reactivate a case that is
        # awaiting a rewrite or a review.
        return

    if action == "lowered_confidence":
        if thesis.status == "invalidated":
            raise ValueError("Invalidated theses cannot lower confidence")
        thesis.confidence = _lower_confidence(thesis.confidence)
        thesis.status = "active"
        thesis.updated_at = now
        return

    if action == "invalidated":
        thesis.status = "invalidated"
        thesis.invalidated_at = now
        thesis.invalidation_reason = _default_invalidation_reason(event, notes)
        thesis.updated_at = now


async def _clear_automatic_review(db: AsyncSession, thesis: Thesis, event: MonitoringEvent) -> None:
    """Clear only a monitoring request, never an investor's unfinished review."""
    if thesis.status != "needs_review" or event.verdict in ("supports", "neutral"):
        return
    from app.services.claim_review import compute_check_in

    # The review was inserted by foreign key, not appended to this relationship.
    await db.flush()
    db.expire(event, ["reviews"])
    if any(state.needs_review for state in await compute_check_in(db, thesis)):
        return

    decisions = select(DecisionSnapshot).where(
        DecisionSnapshot.user_id == thesis.user_id, DecisionSnapshot.thesis_id == thesis.id,
        DecisionSnapshot.bucket != "dismissed",
    )
    # The event that opened the review may have been dismissed first. Look
    # back only as far as the last explicit decision on the case.
    opened = select(MonitoringEvent.raw_data).where(
        MonitoringEvent.thesis_id == thesis.id, MonitoringEvent.severity == "thesis_breaking",
        MonitoringEvent.raw_data["opened_evidence_review"].as_string().in_(["active", "draft"]),
    )
    if thesis.case_changed_at is not None:
        decisions = decisions.where(DecisionSnapshot.decided_at >= thesis.case_changed_at)
        opened = opened.where(MonitoringEvent.created_at >= thesis.case_changed_at)
    last_decision = await db.scalar(decisions.order_by(DecisionSnapshot.decided_at.desc()).limit(1))
    if last_decision:
        opened = opened.where(MonitoringEvent.created_at > last_decision.decided_at)
    marker = await db.scalar(opened.order_by(MonitoringEvent.created_at.desc()).limit(1))
    if marker:
        thesis.status = marker["opened_evidence_review"]
    elif event.severity == "thesis_breaking" and not (event.raw_data or {}).get("opened_evidence_review"):
        # Legacy alerts have no transition marker. Preserve explicit requests
        # to revisit the reason even if this was the last challenging item.
        if last_decision and (
            last_decision.verdict in ("no", "not_sure")
            or (last_decision.condition_snapshot or {}).get("thesis_action") == "rewrite"
        ):
            return
        thesis.status = "active"


async def _apply_signal_decay(
    db: AsyncSession,
    *,
    thesis: Thesis,
    signal: ThesisSignal | None,
    action: str,
) -> None:
    if signal is None:
        return

    if action in IGNORE_ACTIONS:
        signal.consecutive_ignores += 1
        # Floor signals are the monitorability safety net. Never auto-deactivate
        # them on ignores — that would silently recreate the unmonitored-thesis
        # state the floor exists to prevent. The user can still remove a floor
        # signal explicitly (an intentional opt-out, which we respect).
        from app.services.decomposition import FLOOR_SIGNAL_SOURCE

        is_floor_signal = (signal.raw_extraction_json or {}).get("source") == FLOOR_SIGNAL_SOURCE
        if (
            not is_floor_signal
            and signal.consecutive_ignores >= SIGNAL_DECAY_THRESHOLD
            and signal.active
        ):
            signal.active = False
            logger.info(
                "Signal %s auto-deactivated after %d consecutive ignores",
                signal.id,
                signal.consecutive_ignores,
            )
            await _rebuild_interpretation_cache(db, thesis)
        return

    signal.consecutive_ignores = 0


async def _rebuild_interpretation_cache(db: AsyncSession, thesis: Thesis) -> None:
    """Rebuild the interpretation cache after a signal is deactivated."""
    from app.services.decomposition import _sync_interpretation_cache

    result = await db.execute(
        select(ThesisDecomposition)
        .where(
            ThesisDecomposition.thesis_id == thesis.id,
            ThesisDecomposition.status.in_(["confirmed", "partially_confirmed"]),
        )
        .order_by(ThesisDecomposition.version.desc())
        .limit(1)
        .options(
            selectinload(ThesisDecomposition.claims)
            .selectinload(ThesisClaim.entities)
            .selectinload(ThesisEntity.signals)
        )
    )
    decomposition = result.scalar_one_or_none()
    if decomposition is None:
        return

    labels: list[str] = []
    for claim in decomposition.claims:
        if claim.claim_type and claim.claim_type not in labels:
            labels.append(claim.claim_type)

    active_signals = [
        signal
        for claim in decomposition.claims
        for entity in claim.entities
        for signal in entity.signals
        if signal.active
    ]

    _sync_interpretation_cache(
        thesis,
        reason_type=decomposition.reason_type,
        monitorability=decomposition.monitorability,
        labels=labels,
        active_signals=active_signals,
    )


async def review_monitoring_event(
    db: AsyncSession,
    *,
    event: MonitoringEvent,
    thesis: Thesis,
    action: str,
    notes: str | None,
    now: datetime | None = None,
) -> ThesisReview:
    if action not in VALID_REVIEW_ACTIONS:
        raise ValueError("Invalid review action")
    if (
        not thesis.is_current
        or event.thesis_id != thesis.id
        or event.holding_id != thesis.holding_id
        or (thesis.case_changed_at is not None and _norm(event.created_at) < _norm(thesis.case_changed_at))
    ):
        raise StaleMonitoringReviewError("This evidence belongs to an earlier reason. Reopen the position to review it.")

    review_time = now or datetime.now(timezone.utc)
    review = ThesisReview(
        thesis_id=thesis.id,
        monitoring_event_id=event.id,
        action=action,
        notes=notes,
        created_at=review_time,
    )
    db.add(review)

    _apply_review_action(
        thesis=thesis,
        event=event,
        action=action,
        notes=notes,
        now=review_time,
    )
    if action in IGNORE_ACTIONS:
        await _clear_automatic_review(db, thesis, event)

    signal = await _load_signal(db, event.signal_id)
    await _apply_signal_decay(
        db,
        thesis=thesis,
        signal=signal,
        action=action,
    )

    append_log_entry(
        db,
        thesis_id=thesis.id,
        holding_id=event.holding_id,
        user_id=thesis.user_id,
        entry_type=EVIDENCE_REVIEWED,
        content=f"{action}: {event.summary[:200] if event.summary else event.title}",
        metadata={"action": action, "notes": notes, "event_id": str(event.id)},
        claim_id=event.claim_id,
        signal_id=event.signal_id,
    )

    # Relevance instrumentation: record the human verdict on this fired event.
    from app.services.relevance import log_event_reviewed

    log_event_reviewed(event, action, now=review_time)

    # Decision-mirror capture: snapshot the call + what was being bet on, from
    # values already in hand. Best-effort — never blocks the user's decision.
    from app.services.decision_snapshots import capture_event_decision

    await capture_event_decision(db, thesis=thesis, event=event, action=action, notes=notes, now=review_time)

    await db.flush()
    return review

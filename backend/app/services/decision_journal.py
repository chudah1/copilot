"""A read-only, cross-position view of recorded reviews and subsequent evidence."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, literal, or_, select, tuple_

from app.models.claim_review import ClaimReview
from app.models.decision_snapshot import DecisionSnapshot
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.models.thesis_claim import ThesisClaim
from app.models.thesis_entity import ThesisEntity
from app.models.thesis_review import ThesisReview
from app.models.thesis_signal import ThesisSignal
from app.services.decision_mirror import _norm
from app.services.decision_resolution import SOFT_READ_DAYS
from app.services.evidence_alert import EvidenceAlert, evidence_sections
from app.services.monitoring_review import IGNORE_ACTIONS
from app.services.noise_filter import candidate_event_date


async def _check_ins(db, snapshots):
    # submit_claim_reviews uses the same instant for all answers and the snapshot.
    keys = [(s.thesis_id, s.decided_at) for s in snapshots if s.decision_source == "thesis_check_in"]
    answers = defaultdict(list)
    if keys:
        rows = await db.execute(
            select(ClaimReview, ThesisClaim.claim_text)
            .outerjoin(ThesisClaim, ThesisClaim.id == ClaimReview.claim_id)
            .where(tuple_(ClaimReview.thesis_id, ClaimReview.created_at).in_(keys))
            .order_by(ThesisClaim.position, ClaimReview.id)
        )
        for review, label in rows:
            answers[review.thesis_id, review.created_at].append({
                "claim_id": review.claim_id, "label": label or "General evidence",
                "status": review.status, "note": review.notes,
            })
    return answers


def _scope(snap, answers):
    # Some events are attached only to a signal. Follow the same parent
    # relationship as the check-in, preferring an explicit event claim.
    claim = func.coalesce(MonitoringEvent.claim_id, ThesisEntity.claim_id)
    if snap.decision_source == "quarterly_review" or (
        snap.decision_source == "thesis_check_in" and not answers
        and (snap.condition_snapshot or {}).get("thesis_action") in ("reaffirm", "invalidate")
    ):
        return True  # a quarterly or manual review applies to the entire case
    if snap.decision_source == "thesis_check_in":
        ids = [a["claim_id"] for a in answers if a["claim_id"]]
        general = any(a["claim_id"] is None for a in answers)
        return or_(claim.in_(ids), and_(
            general, MonitoringEvent.claim_id.is_(None), MonitoringEvent.signal_id.is_(None),
        ))
    if snap.claim_id:
        return claim == snap.claim_id
    if snap.signal_id:
        return MonitoringEvent.signal_id == snap.signal_id
    return False  # never match an unlinked dismissal by ticker alone


async def _later_evidence(db, snapshots, answers, now):
    # One query per page. A closed follow-up is frozen at its check date.
    windows = []
    for snap in snapshots:
        scope = _scope(snap, answers[snap.thesis_id, snap.decided_at])
        windows.append(and_(
            DecisionSnapshot.id == snap.id, scope,
            MonitoringEvent.id != snap.monitoring_event_id if snap.monitoring_event_id else True,
        ))
    rows = await db.stream(
        select(DecisionSnapshot.id, MonitoringEvent)
        .select_from(DecisionSnapshot)
        .join(MonitoringEvent, and_(
            MonitoringEvent.holding_id == DecisionSnapshot.holding_id,
            MonitoringEvent.thesis_id == DecisionSnapshot.thesis_id,
            MonitoringEvent.created_at > DecisionSnapshot.decided_at,
            or_(DecisionSnapshot.resolved_at.is_(None), MonitoringEvent.created_at <= DecisionSnapshot.resolved_at),
        ))
        .outerjoin(ThesisSignal, ThesisSignal.id == MonitoringEvent.signal_id)
        .outerjoin(ThesisEntity, ThesisEntity.id == ThesisSignal.entity_id)
        .where(
            or_(*windows), MonitoringEvent.created_at <= now,
            MonitoringEvent.event_type.not_in(["monitoring_inactive", "upcoming_earnings"]),
            ~MonitoringEvent.reviews.any(ThesisReview.action.in_(IGNORE_ACTIONS)),
        )
        .order_by(MonitoringEvent.created_at.desc(), MonitoringEvent.id.desc())
        .execution_options(yield_per=100)
    )
    by_id = {s.id: s for s in snapshots}
    evidence = defaultdict(list)
    async for key, event in rows:
        if len(evidence[key]) >= 2:
            continue
        snap = by_id[key]
        # A lookback can first ingest an old article after the decision.
        raw = (event.raw_data or {}).get("evidence") or {}
        published = candidate_event_date({"evidence": {**raw, "date": raw.get("date") or raw.get("event_date")}})
        if published and not (_norm(snap.decided_at) < published <= (_norm(snap.resolved_at) or now)):
            continue
        alert = EvidenceAlert.from_event("", event)
        evidence[key].append({
            "recorded_at": _norm(event.created_at), "fact": alert.fact, "source_url": alert.source_url,
        })
    return evidence


async def get_journal(db, user_id, *, ticker=None, state="all", before=None, limit=20):
    query = (
        select(DecisionSnapshot, Holding.ticker, Holding.name)
        .join(Holding, Holding.id == DecisionSnapshot.holding_id)
        .join(Thesis, Thesis.id == DecisionSnapshot.thesis_id)
        .where(DecisionSnapshot.user_id == user_id, Holding.user_id == user_id,
               Thesis.user_id == user_id, Thesis.holding_id == Holding.id)
    )
    tickers = await db.scalars(query.with_only_columns(Holding.ticker, maintain_column_froms=True)
                               .distinct().order_by(Holding.ticker))
    if ticker:
        query = query.where(Holding.ticker == ticker)
    if state == "checked":
        query = query.where(DecisionSnapshot.resolved_at.is_not(None))
    if state == "pending":
        query = query.where(DecisionSnapshot.resolved_at.is_(None))
    if before:
        cursor = select(DecisionSnapshot.decided_at).where(
            DecisionSnapshot.id == before, DecisionSnapshot.user_id == user_id,
        ).scalar_subquery()
        # Use the model's UUID binding (hyphenated on SQLite, native on Postgres).
        cursor_id = literal(before, type_=DecisionSnapshot.id.type)
        query = query.where(tuple_(DecisionSnapshot.decided_at, DecisionSnapshot.id) < tuple_(cursor, cursor_id))
    rows = (await db.execute(query.order_by(
        DecisionSnapshot.decided_at.desc(), DecisionSnapshot.id.desc(),
    ).limit(limit + 1))).all()
    entries = []
    result = {"entries": entries, "tickers": list(tickers), "next_cursor": None}
    if not rows:
        return result
    snapshots = [row[0] for row in rows[:limit]]
    if len(rows) > limit:
        result["next_cursor"] = snapshots[-1].id
    answers = await _check_ins(db, snapshots)
    now = datetime.now(timezone.utc)
    evidence = await _later_evidence(db, snapshots, answers, now)
    for snap, symbol, name in rows[:limit]:
        saved = snap.condition_snapshot or {}
        outcome = snap.resolution_json or {}
        decided = _norm(snap.decided_at)
        follow_up = _norm(snap.next_test_at) or decided + timedelta(days=SOFT_READ_DAYS)
        text = snap.bet_text or ""
        sections = evidence_sections(text) if snap.decision_source == "event_review" else {}
        if snap.decision_source == "thesis_check_in" and text.startswith("Thesis check-in:"):
            text = ""
        entries.append({
            "id": snap.id, "ticker": symbol, "name": name, "source": snap.decision_source,
            "verdict": snap.verdict, "action": saved.get("thesis_action"),
            "decided_at": decided, "note": saved.get("verdict_note"),
            "reason": saved.get("written_reason") or sections.get("Your reason") or sections.get("Your thesis"),
            "context": sections.get("What changed") or sections.get("What happened") or text,
            "answers": answers[snap.thesis_id, snap.decided_at] if snap.decision_source == "thesis_check_in" else [],
            "evidence": evidence[snap.id], "checked_at": _norm(snap.resolved_at),
            "follow_up_at": None if snap.resolved_at else follow_up,
            "check_due": not snap.resolved_at and follow_up <= now,
            "conditions": (outcome.get("conditions") or []) if snap.resolved_at else [],
        })
    return result

"""Read side of the decision mirror — turns captured/resolved snapshots into the
surfaces that get woven into the product (starting with the weekly digest).

Capture = decision_snapshots, resolution = decision_resolution; this is the query
layer the digest / position page / quarterly review read from.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.claim_review import ClaimReview
from app.models.decision_snapshot import DecisionSnapshot
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.models.thesis_entity import ThesisEntity
from app.models.thesis_signal import ThesisSignal
from app.schemas.claim_review import PriorClaimDecision


def _norm(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _clean(ticker: str) -> str:
    return ticker.replace("_US_EQ", "").replace("_EQ", "")


def _claim_conditions(snap: DecisionSnapshot, claim_id: uuid.UUID) -> list[dict]:
    """Never attribute a portfolio move or another assumption's test to this one."""
    hints = (snap.condition_snapshot or {}).get("watch_hints") or []
    matched = []
    for condition in (snap.resolution_json or {}).get("conditions") or []:
        if not isinstance(condition, dict) or not all(condition.get(key) is not None for key in ("metric", "operator", "threshold", "value_now", "held")):
            continue
        linked = condition.get("claim_id")
        if not linked:
            # Older reads omitted claim_id; only use an unambiguous mapping
            # from the saved rules, never today's edited version of the case.
            ids = {
                hint.get("claim_id") for hint in hints
                if isinstance(hint, dict) and hint.get("kind") == "metric_threshold"
                and hint.get("metric") == condition["metric"] and hint.get("operator") == condition["operator"]
            }
            linked = next(iter(ids)) if len(ids) == 1 else None
        if linked == str(claim_id):
            matched.append(condition)
    return matched


async def get_prior_claim_decisions(
    db: AsyncSession, thesis: Thesis, claim_ids: set[uuid.UUID],
) -> dict[uuid.UUID, PriorClaimDecision]:
    """One previous decision per challenged assumption, preferring a finished check."""
    if not claim_ids:
        return {}
    snap = DecisionSnapshot
    # A check-in is one snapshot plus one answer per assumption at the same
    # instant. An event can link directly or via its signal's parent.
    claim = func.coalesce(snap.claim_id, ThesisEntity.claim_id, ClaimReview.claim_id)
    ranked = (
        select(
            snap.id.label("snapshot_id"), claim.label("claim_id"), ClaimReview.status,
            func.row_number().over(
                partition_by=claim, order_by=(snap.resolved_at.is_(None), snap.decided_at.desc(), snap.id.desc()),
            ).label("rank"),
        )
        .select_from(snap)
        .outerjoin(ClaimReview, and_(
            snap.decision_source == "thesis_check_in",
            ClaimReview.thesis_id == snap.thesis_id, ClaimReview.created_at == snap.decided_at,
        ))
        .outerjoin(ThesisSignal, ThesisSignal.id == snap.signal_id)
        .outerjoin(ThesisEntity, ThesisEntity.id == ThesisSignal.entity_id)
        .where(
            snap.user_id == thesis.user_id, snap.thesis_id == thesis.id, snap.holding_id == thesis.holding_id,
            snap.decision_source.in_(["thesis_check_in", "event_review"]), claim.in_(claim_ids),
        ).subquery()
    )
    rows = await db.execute(
        select(snap, ranked.c.claim_id, ranked.c.status)
        .join(ranked, ranked.c.snapshot_id == snap.id).where(ranked.c.rank == 1)
    )
    prior = {}
    for snapshot, claim_id, answer in rows:
        follow = (snapshot.resolution_json or {}).get("claim_followthrough") or {}
        prior[claim_id] = PriorClaimDecision(
            decided_at=_norm(snapshot.decided_at), resolved_at=_norm(snapshot.resolved_at),
            verdict=answer or snapshot.verdict, action=(snapshot.condition_snapshot or {}).get("thesis_action"),
            conditions=_claim_conditions(snapshot, claim_id) if snapshot.resolved_at else [],
            later_warning=follow.get("broke_after") if follow.get("claim_id") == str(claim_id) else None,
        )
    return prior


async def get_mirror_for_digest(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    period_start: datetime,
    period_end: datetime,
    now: datetime,
    limit: int = 5,
) -> dict:
    """The week's reads (snapshots resolved during the digest period) plus the
    user's open conviction bets (unresolved, soonest next-test first)."""
    read_rows = (
        await db.execute(
            select(DecisionSnapshot, Holding.ticker)
            .join(Holding, Holding.id == DecisionSnapshot.holding_id)
            .where(
                DecisionSnapshot.user_id == user_id,
                DecisionSnapshot.resolved_at.is_not(None),
                DecisionSnapshot.resolved_at >= period_start,
                DecisionSnapshot.resolved_at <= period_end,
            )
            .order_by(DecisionSnapshot.resolved_at.desc())
            .limit(limit)
        )
    ).all()
    reads = [
        {"ticker": _clean(ticker), "bucket": snap.bucket, "read": (snap.resolution_json or {}).get("read")}
        for snap, ticker in read_rows
        if (snap.resolution_json or {}).get("read")
    ]

    open_rows = (
        await db.execute(
            select(DecisionSnapshot, Holding.ticker)
            .join(Holding, Holding.id == DecisionSnapshot.holding_id)
            .where(
                DecisionSnapshot.user_id == user_id,
                DecisionSnapshot.resolved_at.is_(None),
            )
        )
    ).all()
    open_bets = []
    for snap, ticker in open_rows:
        nt = _norm(snap.next_test_at)
        open_bets.append(
            {
                "ticker": _clean(ticker),
                "bucket": snap.bucket,
                "bet_text": snap.bet_text,
                "next_test_at": nt.isoformat() if nt else None,
                "days_until": (nt - now).days if nt else None,
            }
        )
    # Soonest test first; bets with no scheduled test sink to the bottom.
    open_bets.sort(key=lambda b: (b["days_until"] is None, b["days_until"] if b["days_until"] is not None else 0))
    open_bets = open_bets[:limit]

    return {"reads": reads, "open_bets": open_bets}


async def get_decisions_for_holding(
    db: AsyncSession,
    user_id: uuid.UUID,
    holding_id: uuid.UUID,
    *,
    now: datetime,
    limit: int = 20,
) -> list[dict]:
    """Every conviction call on one position, newest first — with its read if
    resolved, or its next-test countdown if still open. The per-name context for
    the position page."""
    rows = (
        await db.execute(
            select(DecisionSnapshot, Thesis.why_own_it)
            .join(Thesis, Thesis.id == DecisionSnapshot.thesis_id)
            .where(
                DecisionSnapshot.user_id == user_id,
                DecisionSnapshot.holding_id == holding_id,
            )
            .order_by(DecisionSnapshot.decided_at.desc())
            .limit(limit * 2)
        )
    ).all()

    out = []
    recent_check_ins: dict[tuple, datetime] = {}
    for snap, written_case in rows:
        resolved = snap.resolved_at is not None
        nt = _norm(snap.next_test_at)
        decided_at = _norm(snap.decided_at)
        if snap.decision_source == "thesis_check_in" and decided_at:
            fingerprint = (
                snap.bucket,
                snap.verdict,
                snap.bet_text,
                (snap.condition_snapshot or {}).get("verdict_note"),
            )
            newer_duplicate_at = recent_check_ins.get(fingerprint)
            if newer_duplicate_at and newer_duplicate_at.date() == decided_at.date():
                continue
            recent_check_ins[fingerprint] = decided_at
        follow_up_at = nt or (decided_at + timedelta(days=90) if decided_at else None)
        bet_text = snap.bet_text
        if snap.decision_source == "thesis_check_in" and (bet_text or "").startswith("Thesis check-in:"):
            bet_text = written_case
        out.append(
            {
                "id": str(snap.id),
                "bucket": snap.bucket,
                "verdict": snap.verdict,
                "decision_source": snap.decision_source,
                "decided_at": decided_at.isoformat() if decided_at else None,
                "bet_text": bet_text,
                "resolved": resolved,
                "read": (snap.resolution_json or {}).get("read") if resolved else None,
                "next_test_days": (nt - now).days if (not resolved and nt) else None,
                "follow_up_at": follow_up_at.isoformat() if (not resolved and follow_up_at) else None,
            }
        )
        if len(out) >= limit:
            break
    return out


def _conditions_outcome(resolution_json: dict | None) -> str | None:
    """'held' if every measured condition still holds, 'broke' if any broke, None
    if the decision had no measurable condition (a vague thesis)."""
    states = [c.get("held") for c in ((resolution_json or {}).get("conditions") or []) if c.get("held") in (True, False)]
    if not states:
        return None
    return "broke" if any(s is False for s in states) else "held"


def _pattern_examples(
    snapshots: list[DecisionSnapshot],
    holdings_by_id: dict[uuid.UUID, Holding],
    *,
    limit: int = 3,
) -> list[dict]:
    rows = sorted(
        snapshots,
        key=lambda snap: _norm(snap.resolved_at) or _norm(snap.decided_at) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    examples: list[dict] = []
    for snap in rows[:limit]:
        holding = holdings_by_id.get(snap.holding_id)
        examples.append(
            {
                "ticker": _clean(holding.ticker) if holding else "?",
                "bucket": snap.bucket,
                "bet_text": snap.bet_text,
                "read": (snap.resolution_json or {}).get("read"),
                "decided_at": _norm(snap.decided_at).isoformat() if _norm(snap.decided_at) else None,
                "resolved_at": _norm(snap.resolved_at).isoformat() if _norm(snap.resolved_at) else None,
            }
        )
    return examples


async def get_decision_patterns(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    min_instances: int = 3,
) -> dict:
    """Aggregate behavioural tendencies across a user's *resolved* calls — the
    quarterly reckoning. A mirror, not a scorekeeper: neutral "N of M" instance
    counts, gated on min_instances so a tendency never gets called from one data
    point. The attention pattern is the rare-but-bulletproof claim-linked one.
    """
    snaps = (
        await db.execute(
            select(DecisionSnapshot).where(
                DecisionSnapshot.user_id == user_id,
                DecisionSnapshot.resolved_at.is_not(None),
            )
        )
    ).scalars().all()
    holdings = (
        await db.execute(
            select(Holding).where(Holding.user_id == user_id)
        )
    ).scalars().all()
    holdings_by_id = {holding.id: holding for holding in holdings}

    patterns: list[dict] = []

    # Attention (claim-linked dismissals) — lead with this when it fires.
    dismissed = [
        s for s in snaps if s.bucket == "dismissed"
        and isinstance(((s.resolution_json or {}).get("claim_followthrough") or {}).get("broke_after"), bool)
    ]
    hits = [s for s in dismissed if (s.resolution_json["claim_followthrough"] or {}).get("broke_after")]
    if len(dismissed) >= min_instances:
        if hits:
            patterns.append({
                "kind": "attention", "tone": "warning",
                "headline": f"After {len(hits)} of {len(dismissed)} dismissals, another serious warning appeared for the same assumption.",
                "detail": "A later warning doesn’t tell us whether the first update was relevant.",
                "instances": len(dismissed), "hits": len(hits),
                "examples": _pattern_examples(hits or dismissed, holdings_by_id),
            })
        else:
            patterns.append({
                "kind": "attention", "tone": "calm",
                "headline": f"No further serious warning appeared after {len(dismissed)} dismissals.",
                "detail": "This counts only updates linked to a specific assumption, up to each follow-up date.",
                "instances": len(dismissed), "hits": 0,
                "examples": _pattern_examples(dismissed, holdings_by_id),
            })

    # Outcome computed once per snapshot, reused for both the count and the gate.
    outcomes = [(s, s.bucket, _conditions_outcome(s.resolution_json)) for s in snaps]

    # Conviction (held through a warning).
    held = [
        (s, o) for s, b, o in outcomes if b == "held" and o is not None
        and (s.condition_snapshot or {}).get("thesis_action") in (None, "reaffirm")
        and s.verdict not in ("not_sure", "lowered_confidence")
    ]
    if len(held) >= min_instances:
        ok = sum(1 for _, o in held if o == "held")
        patterns.append({
            "kind": "conviction", "tone": "neutral",
            "headline": f"After you stood by your reason, the figures met your limits in {ok} of {len(held)} follow-ups.",
            "detail": "This compares your original thresholds with the figures available at each follow-up.",
            "instances": len(held), "hits": ok,
            "examples": _pattern_examples([snap for snap, _ in held], holdings_by_id),
        })

    # Exit (reasoning-not-regret: did the break hold up).
    exited = [(s, o) for s, b, o in outcomes if b == "exited" and o is not None]
    if len(exited) >= min_instances:
        broke = sum(1 for _, o in exited if o == "broke")
        patterns.append({
            "kind": "exit", "tone": "neutral",
            "headline": f"After you questioned a case, at least one figure missed your limit in {broke} of {len(exited)} follow-ups.",
            "detail": "This counts decisions to close a case or say you wouldn’t buy again. It doesn’t track sales.",
            "instances": len(exited), "hits": broke,
            "examples": _pattern_examples([snap for snap, _ in exited], holdings_by_id),
        })

    return {"patterns": patterns, "resolved_count": len(snaps)}

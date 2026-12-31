from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from textwrap import shorten
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.holding import Holding
from app.models.onboarding_draft import OnboardingDraft
from app.models.open_loop_dismissal import OpenLoopDismissal
from app.models.quarterly_review_response import QuarterlyReviewResponse
from app.models.thesis import Thesis
from app.models.user import User
from app.schemas.dashboard import DashboardOpenLoopDismissedResponse, DashboardOpenLoopResponse
from app.services.case_state import classify_case_quality
from app.services.claim_review import ClaimCheckInState
from app.services.dashboard_data import DashboardData, latest_drafts, load_drafts
from app.services.pulse import load_portfolio_cases
from app.services.evidence_alert import EvidenceAlert

DEFAULT_DISMISS_DAYS = 7


@dataclass
class _OpenLoop:
    loop_key: str
    loop_type: str
    holding: Holding
    thesis_id: uuid.UUID | None
    title: str
    detail: str
    opened_at: datetime
    priority: int
    cta_label: str
    cta_href: str


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _age_in_days(value: datetime, *, now: datetime) -> int:
    return max((_as_utc(now) - _as_utc(value)).days, 0)


def _sort_key(loop: _OpenLoop) -> tuple[int, float, str]:
    return (loop.priority, -_as_utc(loop.opened_at).timestamp(), loop.holding.ticker)


def _serialize_loop(loop: _OpenLoop, *, now: datetime) -> DashboardOpenLoopResponse:
    return DashboardOpenLoopResponse(
        loop_key=loop.loop_key,
        loop_type=loop.loop_type,
        holding_id=loop.holding.id,
        thesis_id=loop.thesis_id,
        ticker=loop.holding.ticker,
        name=loop.holding.name,
        title=loop.title,
        detail=loop.detail,
        opened_at=loop.opened_at,
        age_days=_age_in_days(loop.opened_at, now=now),
        priority=loop.priority,
        cta_label=loop.cta_label,
        cta_href=loop.cta_href,
    )


async def _load_latest_quarterly_responses(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
) -> dict[uuid.UUID, QuarterlyReviewResponse]:
    rows = await db.execute(
        select(QuarterlyReviewResponse, Thesis)
        .join(Thesis, Thesis.id == QuarterlyReviewResponse.thesis_id)
        .where(Thesis.user_id == user_id)
        .order_by(QuarterlyReviewResponse.created_at.desc())
    )
    latest_by_thesis: dict[uuid.UUID, QuarterlyReviewResponse] = {}
    for response, thesis in rows.all():
        latest_by_thesis.setdefault(thesis.id, response)
    return latest_by_thesis


def _claim_review_loops(
    *, holding: Holding, thesis: Thesis, states: list[ClaimCheckInState],
) -> list[_OpenLoop]:
    loops: list[_OpenLoop] = []

    for state in states:
        if not state.needs_review or not state.threatens_events:
            continue

        latest_event = max(state.threatens_events, key=lambda event: _as_utc(event.created_at or datetime.now(timezone.utc)))
        oldest_event = min(state.threatens_events, key=lambda event: _as_utc(event.created_at or datetime.now(timezone.utc)))
        claim_key = str(state.claim_id) if state.claim_id is not None else "general"
        latest_event_id = str(latest_event.id)
        opened_at = oldest_event.created_at or latest_event.created_at or datetime.now(timezone.utc)
        loop_key = f"claim_review:{thesis.id}:{claim_key}:{latest_event_id}"
        alert = EvidenceAlert.from_event(holding.ticker, latest_event)
        fact = shorten(alert.fact, width=160, placeholder="…")
        title = f"Analyst forecast: {fact}" if alert.forecast else fact
        reason = state.label if state.claim_id is not None else thesis.why_own_it
        detail = "Does this change why you own this position?"
        if reason:
            assumption = shorten(reason, width=160, placeholder="…").rstrip(".")
            detail = f"Your assumption: {assumption}. Does it still hold?"
        loops.append(
            _OpenLoop(
                loop_key=loop_key,
                loop_type="claim_review",
                holding=holding,
                thesis_id=thesis.id,
                title=title,
                detail=detail,
                opened_at=_as_utc(opened_at),
                priority=0,
                cta_label="Review evidence",
                cta_href=alert.review_path,
            )
        )
    return loops


def _case_quality_loops(*, holding: Holding, thesis: Thesis, now: datetime) -> list[_OpenLoop]:
    case_quality = classify_case_quality(thesis, now=now)
    loops: list[_OpenLoop] = []
    thesis_updated_at = _as_utc(thesis.updated_at or thesis.created_at or now)

    if case_quality.kind == "weak":
        loop_key = f"weak_thesis:{thesis.id}:{int(thesis_updated_at.timestamp())}"
        loops.append(
            _OpenLoop(
                loop_key=loop_key,
                loop_type="weak_thesis",
                holding=holding,
                thesis_id=thesis.id,
                title=f"{holding.ticker} still needs a clearer written case.",
                detail="Name one thing you expect to happen and what would change your mind.",
                opened_at=thesis_updated_at,
                priority=2,
                cta_label="Edit reason",
                cta_href=f"/dashboard/positions/{quote(holding.ticker, safe='')}?tab=thesis&edit=1",
            )
        )

    review_pressure = case_quality.review_pressure
    if case_quality.kind == "review_overdue" and review_pressure is not None:
        opened_at = thesis_updated_at + timedelta(days=review_pressure.review_threshold)
        loop_key = f"review_overdue:{thesis.id}:{int(opened_at.timestamp())}"
        loops.append(
            _OpenLoop(
                loop_key=loop_key,
                loop_type="review_overdue",
                holding=holding,
                thesis_id=thesis.id,
                title=f"Is your reason for holding {holding.ticker} still true?",
                detail=f"You last updated it {review_pressure.days_old} days ago. Check what has changed since then.",
                opened_at=opened_at,
                priority=3,
                cta_label="Review reason",
                cta_href=f"/dashboard/positions/{quote(holding.ticker, safe='')}?tab=thesis",
            )
        )

    return loops


def _quarterly_review_loop(
    *,
    holding: Holding,
    thesis: Thesis,
    response: QuarterlyReviewResponse | None,
) -> _OpenLoop | None:
    if response is None:
        return None
    if response.response not in {"not_sure", "no"}:
        return None
    if thesis.status != "needs_review":
        return None

    response_at = _as_utc(response.created_at)
    loop_key = f"quarterly_unsure:{response.id}:{int(response_at.timestamp())}"
    return _OpenLoop(
        loop_key=loop_key,
        loop_type="quarterly_unsure",
        holding=holding,
        thesis_id=thesis.id,
        title=f"Why do you still hold {holding.ticker}?",
        detail=(
            "At your quarterly review, you said you wouldn’t buy it today."
            if response.response == "no"
            else "At your quarterly review, you weren’t sure you’d buy it today."
        ),
        opened_at=response_at,
        priority=1,
        cta_label="Resolve quarterly call",
        cta_href=f"/dashboard/positions/{quote(holding.ticker, safe='')}?tab=thesis",
    )


def _draft_review_loop(
    *,
    holding: Holding,
    draft: OnboardingDraft | None,
) -> _OpenLoop | None:
    if draft is None or draft.status != "ready":
        return None

    updated_at = _as_utc(draft.updated_at or draft.created_at or datetime.now(timezone.utc))
    loop_key = f"draft_review:{draft.id}:{int(updated_at.timestamp())}"
    return _OpenLoop(
        loop_key=loop_key,
        loop_type="draft_unreviewed",
        holding=holding,
        thesis_id=draft.thesis_id,
        title=f"{holding.ticker} has an AI draft waiting for review.",
        detail="Check the draft before monitoring starts. You can edit it or discard it.",
        opened_at=updated_at,
        priority=4,
        cta_label="Review draft",
        cta_href="/onboarding/review-drafts",
    )


async def list_open_loops(
    db: AsyncSession,
    *,
    user: User,
    holding_id: uuid.UUID | None = None,
    now: datetime | None = None,
    data: DashboardData | None = None,
) -> list[DashboardOpenLoopResponse]:
    reference_now = now or datetime.now(timezone.utc)
    cases = data.cases if data else await load_portfolio_cases(db, user.id, holding_id=holding_id)
    holdings = cases.holdings
    theses_by_holding = cases.theses
    drafts_by_holding = latest_drafts(data.drafts if data else await load_drafts(db, user.id))
    quarterly_by_thesis = await _load_latest_quarterly_responses(db, user_id=user.id)

    loops: list[_OpenLoop] = []
    for holding in holdings:
        if holding.quantity == 0:
            continue
        draft_loop = _draft_review_loop(holding=holding, draft=drafts_by_holding.get(holding.id))
        thesis = theses_by_holding.get(holding.id)
        if draft_loop is not None and (thesis is None or thesis.status == "draft"):
            # A ready draft has one next step. Do not also ask its owner to
            # fix a weak case or review evidence before they have confirmed it.
            loops.append(draft_loop)
            continue
        if thesis is None or thesis.invalidated_at is not None:
            continue

        loops.extend(_case_quality_loops(holding=holding, thesis=thesis, now=reference_now))
        loops.extend(_claim_review_loops(holding=holding, thesis=thesis, states=cases.check_ins[thesis.id]))

        quarterly_loop = _quarterly_review_loop(
            holding=holding,
            thesis=thesis,
            response=quarterly_by_thesis.get(thesis.id),
        )
        if quarterly_loop is not None:
            loops.append(quarterly_loop)

    if not loops:
        return []

    dismissal_rows = (
        await db.execute(
            select(OpenLoopDismissal).where(
                OpenLoopDismissal.user_id == user.id,
                OpenLoopDismissal.loop_key.in_([loop.loop_key for loop in loops]),
                OpenLoopDismissal.dismissed_until > reference_now,
            )
        )
    ).scalars().all()
    dismissed = {row.loop_key for row in dismissal_rows}

    visible_loops = [loop for loop in loops if loop.loop_key not in dismissed]
    visible_loops.sort(key=_sort_key)
    return [_serialize_loop(loop, now=reference_now) for loop in visible_loops]


async def dismiss_open_loop(
    db: AsyncSession,
    *,
    user: User,
    loop_key: str,
    dismiss_for_days: int = DEFAULT_DISMISS_DAYS,
    now: datetime | None = None,
) -> DashboardOpenLoopDismissedResponse:
    reference_now = now or datetime.now(timezone.utc)
    dismissed_until = reference_now + timedelta(days=max(dismiss_for_days, 1))

    existing = (
        await db.execute(
            select(OpenLoopDismissal).where(
                OpenLoopDismissal.user_id == user.id,
                OpenLoopDismissal.loop_key == loop_key,
            )
        )
    ).scalar_one_or_none()

    if existing is None:
        existing = OpenLoopDismissal(
            user_id=user.id,
            loop_key=loop_key,
            dismissed_until=dismissed_until,
            updated_at=reference_now,
        )
        db.add(existing)
    else:
        existing.dismissed_until = dismissed_until
        existing.updated_at = reference_now

    await db.commit()
    return DashboardOpenLoopDismissedResponse(
        ok=True,
        loop_key=loop_key,
        dismissed_until=dismissed_until,
    )

"""First-party, browser-level conversion counts. No account or company identifiers."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal, get_args
from uuid import UUID

from fastapi import BackgroundTasks, Request
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.models.activation import Activation

logger = logging.getLogger(__name__)
BrowserStage = Literal["visit", "research_started", "report", "follow_auth"]
WriteStage = Literal["signed_up", "followed", "reason_saved"]
DecisionStage = Literal["profile", "monitored", "evidence_reviewed", "decided", "followup_closed"]
PROFILES = ("thesis_driven", "hearsay_driven")
WEEK = timedelta(days=7)


def measurement_allowed(request: Request) -> bool:
    return bool(settings.metrics_token.strip()) and request.headers.get("DNT") != "1" and request.headers.get("Sec-GPC") != "1"


def visitor_from(request: Request) -> UUID | None:
    if not measurement_allowed(request):
        return None
    try:
        visitor = UUID(request.headers.get("X-Penkeep-Visitor", ""))
    except ValueError:
        return None
    return visitor if visitor.version == 4 else None


def decision_consent(request: Request) -> bool:
    return request.headers.get("X-Penkeep-Usage") == "decisions-v2"


async def record(
    db: AsyncSession, visitor: UUID, stage: BrowserStage | WriteStage | DecisionStage, now: datetime,
    *, decisions: bool = False, also: tuple[DecisionStage, ...] = (), profile: str | None = None,
    check_finished: datetime | None = None,
):
    """Atomic first-write-wins, even when the report beats the visit request."""
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    # A v2 choice generates a fresh UUID. Never enroll a legacy row on conflict.
    values = {"visited_at": now, "decision_metrics": True if decisions else None}
    updates = {}
    needed = []
    if stage in get_args(DecisionStage) and not decisions:
        return
    if stage == "monitored":
        # A successful live check can predate consent. Don't backfill it or
        # create a visitor just because a background client polled coverage.
        if check_finished:
            await db.execute(update(Activation).where(
                Activation.visitor_id == visitor, Activation.decision_metrics.is_(True),
                Activation.monitored_at.is_(None), Activation.visited_at <= check_finished,
                Activation.visited_at > now - timedelta(days=90),
            ).values(monitored_at=now))
            await db.commit()
        return
    if stage == "profile":
        if profile not in PROFILES:
            return
        values["profile"] = updates["profile"] = profile
        needed.append(Activation.profile.is_(None))
    elif stage == "visit":
        # Only an actual foreground visit can count as a return. Never infer
        # one from the scheduler, a token refresh, or an idle tab's SWR fetch.
        for anchor, target, pending, result in (
            (Activation.visited_at, Activation.returned_at, None, now),
            (Activation.followed_at, Activation.returned_after_follow, False, True),
            (Activation.reason_saved_at, Activation.returned_after_save_at, None, now),
        ):
            eligible = and_(target.is_(pending), anchor.between(now - WEEK, now - timedelta(days=1)))
            updates[target.key] = case((eligible, result), else_=target)
            needed.append(eligible)
    else:
        stages = ["research_started", "report"] if stage == "report" else [stage, *also]
        for name in stages:
            field = getattr(Activation, name + "_at")
            values[field.key] = now
            updates[field.key] = func.coalesce(field, now)
            needed.append(field.is_(None))
        if stage == "followed":
            # The conflict guard only admits a first follow. Repeats must not
            # restart the window or opt legacy follows into partial observation.
            values["returned_after_follow"] = updates["returned_after_follow"] = False
    stmt = insert(Activation).values(visitor_id=visitor, **values)
    await db.execute(stmt.on_conflict_do_update(
        index_elements=[Activation.visitor_id], set_=updates,
        where=and_(or_(*needed), Activation.decision_metrics.is_(True if decisions else None),
                   Activation.visited_at > now - timedelta(days=90)),
    ))
    await db.commit()


async def _record_committed(bind, visitor: UUID, stage: WriteStage | DecisionStage, at: datetime, **options):
    try:
        async with AsyncSession(bind) as db:
            await record(db, visitor, stage, at, **options)
    except Exception:
        logger.warning("Could not record activation milestone: %s", stage)


def after_save(request: Request, tasks: BackgroundTasks, db: AsyncSession, stage: WriteStage):
    """Call only after the product transaction commits. Never delay the response."""
    if visitor := visitor_from(request):
        tasks.add_task(_record_committed, db.bind, visitor, stage, datetime.now(timezone.utc),
                       decisions=decision_consent(request))


def decision_milestone(
    request: Request, tasks: BackgroundTasks, db: AsyncSession, stage: DecisionStage,
    *also: DecisionStage, profile: str | None = None, check_finished: datetime | None = None,
):
    """Only server-confirmed actions. No account, holding or evidence identifiers."""
    if decision_consent(request) and (visitor := visitor_from(request)):
        tasks.add_task(_record_committed, db.bind, visitor, stage, datetime.now(timezone.utc),
                       decisions=True, also=also, profile=profile, check_finished=check_finished)


def decision_saved(
    request: Request, tasks: BackgroundTasks, db: AsyncSession, *, reviewed: bool = False, closed: bool = False,
):
    milestones: list[DecisionStage] = []
    if reviewed:
        milestones.append("evidence_reviewed")
    if closed:
        milestones.append("followup_closed")
    decision_milestone(request, tasks, db, "decided", *milestones)


async def purge_activations():
    async with async_session() as db:
        await db.execute(delete(Activation).where(
            Activation.visited_at < datetime.now(timezone.utc) - timedelta(days=90)
        ))
        await db.commit()


async def activation_report(db: AsyncSession, days: int, now: datetime) -> dict:
    """No visitor rows or identifiers leave the database."""
    a = Activation
    start = now - timedelta(days=days)
    milestones = {
        "research_started": a.research_started_at, "report": a.report_at,
        "signed_up": a.signed_up_at, "followed": a.followed_at, "reason_saved": a.reason_saved_at,
    }
    # Sign-up is a parallel metric: existing accounts can follow without registering.
    sequence = ["research_started", "report", "followed", "reason_saved"]
    counts = {name: func.count(field) for name, field in milestones.items()}
    counts["visitors"] = func.count()
    # A story can go straight to sign-in without showing a report first.
    counts["handoffs"] = func.count(a.follow_auth_at)
    counts["handoff_signups"] = func.count().filter(a.signed_up_at >= a.follow_auth_at)
    counts["handoff_follows"] = func.count().filter(a.followed_at >= a.follow_auth_at)
    prior = a.visited_at
    ordered = []
    for name in sequence:
        field = milestones[name]
        ordered.append(field >= prior)
        counts["step_" + name] = func.count().filter(*ordered)
        prior = field
    groups = {
        "after_visit": (a.visited_at, a.returned_at.is_not(None), []),
        "after_follow": (a.followed_at, a.returned_after_follow.is_(True), [a.returned_after_follow.is_not(None)]),
        "after_save": (a.reason_saved_at, a.returned_after_save_at.is_not(None), []),
        "after_ordered_save": (a.reason_saved_at, a.returned_after_save_at.is_not(None), ordered),
    }
    for name, (anchor, returned, filters) in groups.items():
        mature = anchor <= now - WEEK
        counts[name + "_eligible"] = func.count().filter(*filters, mature)
        counts[name + "_returned"] = func.count().filter(*filters, mature, returned)
        counts[name + "_pending"] = func.count().filter(*filters, anchor > now - WEEK)
    query = select(*(expr.label(key) for key, expr in counts.items())).select_from(a).where(
        a.visited_at.between(start, now)
    )
    totals = (await db.execute(query)).mappings().one()

    def rate(count, base):
        return round(count / base, 4) if base else None

    funnel = []
    previous = totals["visitors"]
    for name in sequence:
        count = totals["step_" + name]
        funnel.append({"stage": name, "count": count, "lost": previous - count, "conversion": rate(count, previous)})
        previous = count
    retention = {}
    for name in groups:
        eligible = totals[name + "_eligible"]
        returned = totals[name + "_returned"]
        retention[name] = {
            "eligible": eligible, "pending": totals[name + "_pending"],
            "returned": returned, "rate": rate(returned, eligible),
        }
    return {
        "first_visit_from": start, "as_of": now, "visitors": totals["visitors"],
        "milestones": {name: totals[name] for name in milestones},
        "ordered_funnel": funnel,
        "follow_auth": {
            "sent_to_sign_in": totals["handoffs"], "signed_up_after": totals["handoff_signups"],
            "followed_after": totals["handoff_follows"],
            "conversion": rate(totals["handoff_follows"], totals["handoffs"]),
        },
        "seven_day_return": retention,
        "decision_loop": await _decision_loop(db, start, now),
    }


async def _decision_loop(db: AsyncSession, start: datetime, now: datetime) -> dict:
    a = Activation
    # Restrict output keys even if a malformed value somehow reached storage.
    segment = case((a.profile.in_(PROFILES), a.profile), else_="unknown")
    eligible = a.reason_saved_at <= now - WEEK
    counts = {
        "visitors": func.count(), "activated": func.count(a.reason_saved_at),
        "monitored": func.count(a.monitored_at), "evidence_reviewed": func.count(a.evidence_reviewed_at),
        "decided": func.count(a.decided_at), "followup_closed": func.count(a.followup_closed_at),
        "ordered_loop": func.count().filter(
            a.monitored_at >= a.reason_saved_at, a.evidence_reviewed_at >= a.monitored_at,
            a.decided_at >= a.evidence_reviewed_at, a.followup_closed_at >= a.decided_at,
        ),
        "eligible": func.count().filter(eligible),
        "returned": func.count().filter(eligible, a.returned_after_save_at.is_not(None)),
    }
    rows = (await db.execute(select(
        segment.label("segment"), *(expr.label(key) for key, expr in counts.items()),
    ).where(a.decision_metrics.is_(True), a.visited_at.between(start, now)).group_by(segment))).mappings()
    result = {key: dict.fromkeys(counts, 0) for key in ("all", *PROFILES, "unknown")}
    for row in rows:
        for key in counts:
            result[row["segment"]][key] = row[key]
            result["all"][key] += row[key]
    for group in result.values():
        base, returned = group.pop("eligible"), group.pop("returned")
        group["seven_day_return_after_save"] = {
            "eligible": base, "pending": group["activated"] - base, "returned": returned,
            "rate": round(returned / base, 4) if base else None,
        }
    return result

"""First-party, browser-level conversion counts. No account or company identifiers."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Request
from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.models.activation import Activation

logger = logging.getLogger(__name__)
BrowserStage = Literal["visit", "research_started", "report", "follow_auth"]
WriteStage = Literal["signed_up", "followed", "reason_saved"]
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


async def record(db: AsyncSession, visitor: UUID, stage: BrowserStage | WriteStage, now: datetime):
    """Atomic first-write-wins, even when the report beats the visit request."""
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    values = {"visited_at": now}
    updates = {}
    needed = []
    if stage == "visit":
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
        stages = ["research_started", "report"] if stage == "report" else [stage]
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
        index_elements=[Activation.visitor_id], set_=updates, where=or_(*needed),
    ))
    await db.commit()


async def _record_committed(bind, visitor: UUID, stage: WriteStage, at: datetime):
    try:
        async with AsyncSession(bind) as db:
            await record(db, visitor, stage, at)
    except Exception:
        logger.warning("Could not record activation milestone: %s", stage)


def after_save(request: Request, tasks: BackgroundTasks, db: AsyncSession, stage: WriteStage):
    """Call only after the product transaction commits. Never delay the response."""
    if visitor := visitor_from(request):
        tasks.add_task(_record_committed, db.bind, visitor, stage, datetime.now(timezone.utc))


async def purge_activations():
    async with async_session() as db:
        await db.execute(delete(Activation).where(
            Activation.visited_at < datetime.now(timezone.utc) - timedelta(days=90)
        ))
        await db.commit()


async def activation_report(db: AsyncSession, days: int, now: datetime) -> dict:
    """One aggregate query. No visitor rows or identifiers leave the database."""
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
    }

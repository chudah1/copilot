"""Evaluate recent releases, including missed runs and unavailable sources."""
import logging
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import or_, select

from app.database import async_session
from app.models.earnings_calendar import EarningsCalendar
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.models.user import User
from app.services.check_now import run_check_now

logger = logging.getLogger(__name__)

CATCH_UP_DAYS = 3


def _active_cases():
    return (
        select(Holding, Thesis).select_from(Holding)
        .join(Thesis, (Thesis.holding_id == Holding.id) & (Thesis.user_id == Holding.user_id))
        .join(User, User.id == Holding.user_id)
        .where(Thesis.status.in_(("active", "needs_review")), Thesis.invalidated_at.is_(None))
    )


async def _release_targets(today: datetime):
    start = today - timedelta(days=CATCH_UP_DAYS)

    def releases(column):
        return (
            _active_cases()
            .join(EarningsCalendar, EarningsCalendar.ticker == Holding.ticker)
            .where(column >= start, column < today)
            .with_only_columns(
                Holding.id.label("holding_id"), Thesis.id.label("thesis_id"),
                Holding.user_id, Holding.ticker, column.label("report_at"),
            )
        )

    # A calendar refresh may have replaced the reported date with the next
    # quarter. Both fields can also describe the same day at different times.
    async with async_session() as db:
        rows = (await db.execute(
            releases(EarningsCalendar.report_date).union_all(releases(EarningsCalendar.previous_report_date))
        )).all()
    targets = {}
    for row in rows:
        report_at = row.report_at
        if report_at.tzinfo is None:  # SQLite reads UTC timestamps as naive.
            report_at = report_at.replace(tzinfo=timezone.utc)
        day = report_at.astimezone(timezone.utc).date()
        targets[row.holding_id, row.thesis_id, day] = (row, day)
    return targets.values()


async def run_post_earnings_evaluation() -> dict:
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = dict(targets=0, evaluated=0, already_checked=0, skipped=0, deferred=0,
                  no_data=0, failed=0, emails_sent=0, email_failures=0)
    try:
        targets = await _release_targets(today)
    except Exception:
        logger.exception("Post-earnings target lookup failed")
        return {"status": "error", **counts}

    counts["targets"] = len(targets)
    for target, report_day in targets:
        ticker = target.ticker
        cutoff = datetime.combine(report_day + timedelta(days=1), time.min, timezone.utc)
        # A later case (including a rewrite in place) cannot inherit this release.
        live_case = _active_cases().where(
            Holding.id == target.holding_id, Holding.user_id == target.user_id,
            Holding.ticker == ticker, Thesis.id == target.thesis_id,
            Thesis.created_at < cutoff,
            or_(Thesis.case_changed_at.is_(None), Thesis.case_changed_at < cutoff),
        )
        try:
            # run_check_now deliberately rolls back its caller-owned session
            # before external work. Give every target a fresh session so that
            # rollback cannot expire the ORM objects for the next holding.
            async with async_session() as db:
                pair = (await db.execute(live_case)).one_or_none()
                if pair is None:
                    counts["skipped"] += 1
                    continue
                holding, thesis = pair

                # The check queues one earnings email alongside its evidence
                # and receipt. A later catch-up must not send another copy.
                result = await run_check_now(
                    holding, thesis, db, trigger="post_earnings", report_day=report_day,
                )
                if result.status != "completed":
                    if result.status in {"already_checked", "no_data"}:
                        counts[result.status] += 1
                    elif result.status in {"running", "rate_limited"}:
                        counts["deferred"] += 1
                    else:
                        counts["failed"] += 1
                    continue
                counts["evaluated"] += 1
                if result.email_sent is not None:
                    counts["emails_sent" if result.email_sent else "email_failures"] += 1
        except Exception as exc:
            counts["failed"] += 1
            logger.error(
                "Post-earnings eval failed for %s / user %s: %s",
                ticker,
                target.user_id,
                exc,
                exc_info=True,
            )

    status = "ok"
    if counts["failed"] or counts["no_data"]:
        status = "partial" if counts["evaluated"] or counts["already_checked"] else "error"
    elif counts["deferred"] or counts["email_failures"]:
        status = "partial"
    logger.info("Post-earnings evaluation %s: %s", status, counts)
    return {"status": status, **counts}

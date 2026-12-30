from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import func, select

from app.models.digest import Digest
from app.models.email_outbox import EmailOutbox
from app.services.user_preferences import get_user_prefs

DIGEST_HOUR_UTC = 18
_CADENCE_DAYS = {"weekly": 7, "fortnightly": 14, "monthly": 28}


class DigestWindow(NamedTuple):
    period_start: datetime
    eligible_at: datetime


def next_run(now: datetime) -> datetime:
    sunday = now.replace(hour=DIGEST_HOUR_UTC, minute=0, second=0, microsecond=0) + timedelta(days=6 - now.weekday())
    return sunday if sunday > now else sunday + timedelta(days=7)


async def delivery_window(db, user, now: datetime) -> DigestWindow | None:
    """Start after the last delivered cutoff, even if one or more runs were missed."""
    prefs = get_user_prefs(user)
    if not prefs.email_enabled or prefs.digest_frequency == "none":
        return None
    pending_email = select(EmailOutbox.id).where(
        EmailOutbox.user_id == user.id,
        EmailOutbox.kind == "digest",
        EmailOutbox.status == "pending",
    ).exists()
    last, pending = (await db.execute(select(
        func.max(Digest.period_end), pending_email,
    ).where(Digest.user_id == user.id, Digest.status == "sent"))).one()
    if pending:
        # The outbox owns this period until delivery succeeds or retries end.
        return None
    cadence = timedelta(days=_CADENCE_DAYS[prefs.digest_frequency])
    if last is None:
        return DigestWindow(now - cadence, now)
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    # Preserve the Sunday job's one-day tolerance for late runs. It affects
    # eligibility only; it must never truncate the evidence window.
    return DigestWindow(last, last + cadence - timedelta(days=1))


async def eligible_from(db, user, now: datetime) -> datetime | None:
    window = await delivery_window(db, user, now)
    return window.eligible_at if window else None

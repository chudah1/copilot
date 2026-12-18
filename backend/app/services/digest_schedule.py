from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models.digest import Digest
from app.services.user_preferences import get_user_prefs

DIGEST_HOUR_UTC = 18


def next_run(now: datetime) -> datetime:
    sunday = now.replace(hour=DIGEST_HOUR_UTC, minute=0, second=0, microsecond=0) + timedelta(days=6 - now.weekday())
    return sunday if sunday > now else sunday + timedelta(days=7)


async def eligible_from(db, user, now: datetime) -> datetime | None:
    """Earliest eligible delivery; only sent digests count, not in-app previews."""
    prefs = get_user_prefs(user)
    if not prefs.email_enabled or prefs.digest_frequency == "none":
        return None
    last = await db.scalar(select(func.max(Digest.period_end)).where(
        Digest.user_id == user.id, Digest.status == "sent"
    ))
    if last is None:
        return now
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    days = {"fortnightly": 13, "monthly": 27}.get(prefs.digest_frequency, 6)
    return last + timedelta(days=days)

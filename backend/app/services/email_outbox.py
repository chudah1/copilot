"""Commit email intent with its evidence. No database connection is held during delivery."""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.database import async_session
from app.models import Digest, EmailOutbox, Holding, MonitoringEvent, Thesis, User, WorkLease
from app.models.thesis import CURRENT_THESIS_STATUSES
from app.services import email
from app.services.monitoring_guard import on_current_case
from app.services.user_preferences import get_user_prefs
from app.services.work_lease import acquire_lease, owns_lease, release_lease

logger = logging.getLogger(__name__)
_MAX_ATTEMPTS = 5
_MAX_AGE = timedelta(hours=20)


async def enqueue_email(db, *, user_id, kind, key, payload, event_id=None, digest_id=None) -> uuid.UUID:
    if (kind not in {"monitoring", "earnings", "digest"} or not key or len(key) > 200
            or (kind == "digest") != bool(digest_id) or bool(event_id) == bool(digest_id)):
        raise ValueError("An email needs one matching origin and a stable delivery key")
    await db.flush()
    now = datetime.now(timezone.utc)
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    row = insert(EmailOutbox).values(
        key=key, kind=kind, user_id=user_id, event_id=event_id, digest_id=digest_id,
        payload=payload, created_at=now, available_at=now,
    ).on_conflict_do_nothing(index_elements=[EmailOutbox.key])
    if row_id := await db.scalar(row.returning(EmailOutbox.id)):
        return row_id
    return (await db.execute(select(EmailOutbox.id).where(
        EmailOutbox.key == key, EmailOutbox.user_id == user_id,
        EmailOutbox.event_id == event_id, EmailOutbox.digest_id == digest_id, EmailOutbox.kind == kind,
    ))).scalar_one()


async def _recipient(db, row):
    user = await db.get(User, row.user_id)
    if not user or not user.email:
        return None
    prefs = get_user_prefs(user)
    if not prefs.email_enabled:
        return None
    if row.kind == "digest":
        digest = await db.get(Digest, row.digest_id)
        if (not digest or digest.user_id != user.id or digest.status != "pending"
                or prefs.digest_frequency == "none"
                or (digest.content.get("following_count") and not prefs.following_digest)):
            return None
    else:
        if row.kind == "earnings" and not prefs.earnings_alerts:
            return None
        if (row.kind == "monitoring" and prefs.notification_sensitivity != "all"
                and row.payload.get("severity") != "thesis_breaking"):
            return None
        current = await db.scalar(
            select(MonitoringEvent.id).join(Thesis).join(Holding, Holding.id == Thesis.holding_id).where(
                MonitoringEvent.id == row.event_id, Thesis.user_id == user.id,
                Holding.user_id == user.id, MonitoringEvent.holding_id == Holding.id,
                Thesis.status.in_(CURRENT_THESIS_STATUSES), Thesis.invalidated_at.is_(None),
                on_current_case(MonitoringEvent.created_at), ~MonitoringEvent.reviews.any(),
            )
        )
        if not current:
            return None
    return user.email


async def _send(row, recipient):
    if row.kind == "monitoring":
        from app.services.alerts import send_queued_monitoring_alert
        return await send_queued_monitoring_alert(recipient, row.payload, idempotency_key=row.key)
    send = email.send_digest_email if row.kind == "digest" else email.send_earnings_alert_email
    return await send(to_email=recipient, subject=row.payload["subject"],
                      html_content=row.payload["html"], idempotency_key=row.key)


async def _finish(db, row, state, now):
    row.status = state
    row.payload = {}  # No duplicate private content after delivery, cancellation or exhaustion.
    row.sent_at = now if state == "sent" else None
    if row.digest_id:
        digest = await db.get(Digest, row.digest_id)
        if digest and digest.user_id == row.user_id and digest.status == "pending":
            digest.status = "ready" if state == "cancelled" else state
            digest.sent_at = row.sent_at
            if state == "sent" and digest.content.get("holdings_count"):
                from app.services.onboarding import mark_digest_received
                await mark_digest_received(db, row.user_id)


async def deliver_email(session_factory, outbox_id, *, now=None) -> bool:
    """A lost response can be retried with the very same provider idempotency key."""
    current = now or datetime.now(timezone.utc)
    lease_key = f"mail:{outbox_id}"
    try:
        async with session_factory() as db:
            token = await acquire_lease(db, lease_key, now=current, ttl=timedelta(minutes=3))
            if not token:
                return False
            row = await db.get(EmailOutbox, outbox_id)
            if not row or row.status != "pending" or row.available_at > current:
                return bool(row and row.status == "sent")
            recipient = await _recipient(db, row)
            if not recipient or current - row.created_at >= _MAX_AGE or row.attempts >= _MAX_ATTEMPTS:
                await _finish(db, row, "failed" if recipient else "cancelled", current)
                await release_lease(db, lease_key, token)
                await db.commit()
                return False
            row.attempts += 1
            await db.commit()

        try:
            accepted = await _send(row, recipient)
        except Exception as exc:
            logger.warning("Email provider failed (%s)", type(exc).__name__)
            accepted = False

        async with session_factory() as db:
            finished = now or datetime.now(timezone.utc)
            if not await owns_lease(db, lease_key, token, now=finished):
                return False
            row = await db.get(EmailOutbox, outbox_id)
            if row and row.status == "pending":
                if accepted or row.attempts >= _MAX_ATTEMPTS:
                    await _finish(db, row, "sent" if accepted else "failed", finished)
                else:
                    row.available_at = finished + timedelta(minutes=5 * 3 ** (row.attempts - 1))
            await release_lease(db, lease_key, token)
            await db.commit()
            return bool(accepted)
    except Exception as exc:
        logger.error("Email delivery not confirmed (%s)", type(exc).__name__)
        return False


async def retry_pending_emails():
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        ids = (await db.scalars(select(EmailOutbox.id).where(
            EmailOutbox.status == "pending", EmailOutbox.available_at <= now,
        ).order_by(EmailOutbox.available_at).limit(100))).all()
    remaining = []
    for row_id in ids:
        if not await deliver_email(async_session, row_id):
            remaining.append(row_id)
    # An opt-out or a second worker holding the lease isn't a provider error.
    sent = len(ids) - len(remaining)
    cancelled = failed = 0
    if remaining:
        async with async_session() as db:
            statuses = (await db.execute(select(EmailOutbox.id, EmailOutbox.status).where(
                EmailOutbox.id.in_(remaining)
            ))).all()
            busy = set(await db.scalars(select(WorkLease.key).where(
                WorkLease.key.in_([f"mail:{row_id}" for row_id in remaining]),
                WorkLease.expires_at > datetime.now(timezone.utc),
            )))
        for row_id, state in statuses:
            if state == "cancelled":
                cancelled += 1
            elif state == "failed" or (state == "pending" and f"mail:{row_id}" not in busy):
                failed += 1
    return {"status": "ok" if not failed else "partial" if sent else "error",
            "due": len(ids), "sent": sent, "cancelled": cancelled, "failed": failed}

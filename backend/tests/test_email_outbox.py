import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from sqlalchemy import select

from app.models import Digest
from app.models.email_outbox import EmailOutbox
from app.services import email, email_outbox as outbox


async def queue_digest(db, user):
    now = datetime.now(timezone.utc)
    digest = Digest(user_id=user.id, period_start=now - timedelta(days=7), period_end=now,
                    content={"holdings_count": 1}, status="pending")
    db.add(digest)
    await db.flush()
    async def enqueue():
        return await outbox.enqueue_email(db, user_id=user.id, kind="digest", key=f"digest:{digest.id}",
                                          digest_id=digest.id, payload={"subject": "Report", "html": "Private case"})
    row_id = await enqueue()
    assert await enqueue() == row_id
    return row_id, digest


async def test_retry_after_restart_uses_same_key_and_stops(db, test_user, job_session_factory, monkeypatch):
    row_id, digest = await queue_digest(db, test_user)
    await db.commit()
    send = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(email, "send_digest_email", send)
    now = datetime.now(timezone.utc)
    assert not await outbox.deliver_email(job_session_factory, row_id, now=now)
    assert not await outbox.deliver_email(job_session_factory, row_id, now=now)
    send.assert_awaited_once()
    await db.refresh(digest)
    assert digest.status == "pending" and digest.sent_at is None
    late = now + timedelta(minutes=10)
    assert await outbox.deliver_email(job_session_factory, row_id, now=late)
    await outbox.deliver_email(job_session_factory, row_id, now=late)
    assert send.await_count == 2
    assert {call.kwargs["idempotency_key"] for call in send.await_args_list} == {f"digest:{digest.id}"}
    await db.refresh(digest)
    assert digest.status == "sent" and digest.sent_at
    assert not (await db.get(EmailOutbox, row_id)).payload


async def test_rollback_and_unsubscribe_prevent_send(db, test_user, job_session_factory, monkeypatch):
    send = AsyncMock()
    monkeypatch.setattr(email, "send_digest_email", send)
    await queue_digest(db, test_user)
    await db.rollback()
    assert await db.scalar(select(EmailOutbox)) is None
    await db.refresh(test_user)
    row_id, digest = await queue_digest(db, test_user)
    test_user.preferences = {"digest_frequency": "none"}
    await db.commit()
    monkeypatch.setattr(outbox, "async_session", job_session_factory)
    result = await outbox.retry_pending_emails()
    assert result["status"] == "ok" and result["cancelled"] == 1
    send.assert_not_awaited()
    assert (await db.get(EmailOutbox, row_id)).status == "cancelled"
    await db.refresh(digest)
    assert digest.status == "ready" and not digest.sent_at


async def test_only_one_worker_sends_while_the_provider_is_slow(db, test_user, job_session_factory, monkeypatch):
    row_id, _ = await queue_digest(db, test_user)
    await db.commit()
    waiting, resume = asyncio.Event(), asyncio.Event()

    async def slow(**kwargs):
        waiting.set()
        await resume.wait()
        return True

    send = AsyncMock(side_effect=slow)
    monkeypatch.setattr(email, "send_digest_email", send)
    first = asyncio.create_task(outbox.deliver_email(job_session_factory, row_id))
    try:
        await asyncio.wait_for(waiting.wait(), timeout=2)
        assert not await outbox.deliver_email(job_session_factory, row_id)
        monkeypatch.setattr(outbox, "async_session", job_session_factory)
        result = await outbox.retry_pending_emails()
        assert result["status"] == "ok" and result["sent"] == 0
    finally:
        resume.set()
    assert await first
    send.assert_awaited_once()


async def test_retry_exhaustion_does_not_advance_digest_cutoff(db, test_user, job_session_factory, monkeypatch, caplog):
    row_id, digest = await queue_digest(db, test_user)
    await db.commit()
    send = AsyncMock(side_effect=RuntimeError("private recipient"))
    monkeypatch.setattr(email, "send_digest_email", send)
    start = datetime.now(timezone.utc)
    for minutes in [0, 6, 25, 90, 240, 600]:
        assert not await outbox.deliver_email(job_session_factory, row_id, now=start + timedelta(minutes=minutes))
    assert send.await_count == 5
    await db.refresh(digest)
    assert digest.status == "failed" and digest.sent_at is None
    row = await db.get(EmailOutbox, row_id)
    assert row.status == "failed" and row.payload == {}
    assert "private recipient" not in caplog.text

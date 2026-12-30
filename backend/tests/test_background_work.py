from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from fastapi import BackgroundTasks
from sqlalchemy import select

from app.services import background_work as queue
from app.models import BackgroundWork


async def test_busy_checks_defer_without_spending_provider_retries(db, test_user, job_session_factory, monkeypatch):
    from app.services.check_now import CheckNowResult, _require_finished_check

    async def busy(*args):
        _require_finished_check(CheckNowResult(status="running"))

    row = await queue.enqueue_work(db, None, "first_pulse", user_id=test_user.id)
    await db.commit()
    monkeypatch.setattr(queue, "_dispatch", busy)
    for _ in range(4):
        when = row.available_at
        assert await queue.run_work(job_session_factory, row.id, now=when) == "skipped"
        await db.refresh(row)
        assert row.status == "pending" and row.attempts == 0 and row.available_at > when
    monkeypatch.setattr(queue, "_dispatch", AsyncMock())
    assert await queue.run_work(job_session_factory, row.id, now=row.available_at) == "completed"
    await db.refresh(row)
    assert row.attempts == 1 and row.key is None


async def test_first_check_is_not_stuck_behind_daily_batch(db, test_user, job_session_factory, monkeypatch):
    now = datetime.now(timezone.utc) - timedelta(minutes=1)
    for n in range(25):
        db.add(BackgroundWork(kind="daily", key=f"daily:{n}", user_id=test_user.id,
                              created_at=now, available_at=now))
    await queue.enqueue_work(db, None, "first_pulse", user_id=test_user.id)
    await db.commit()
    dispatch = AsyncMock()
    monkeypatch.setattr(queue, "_dispatch", dispatch)
    await queue.drain_work(session_factory=job_session_factory)
    assert dispatch.await_args_list[0].args[0].kind == "first_pulse"
    assert any(call.args[0].kind == "daily" for call in dispatch.await_args_list)


async def test_daily_checks_progress_during_interactive_backlog(db, test_user, job_session_factory, monkeypatch):
    now = datetime.now(timezone.utc) - timedelta(minutes=2)
    db.add(BackgroundWork(kind="daily", key="daily", user_id=test_user.id, created_at=now, available_at=now))
    later = now + timedelta(minutes=1)
    for n in range(25):
        db.add(BackgroundWork(kind="manual", key=f"manual:{n}", user_id=test_user.id,
                              created_at=later, available_at=later))
    await db.commit()
    dispatch = AsyncMock()
    monkeypatch.setattr(queue, "_dispatch", dispatch)
    summary = await queue.drain_work(session_factory=job_session_factory)
    assert summary["completed"] == 24
    assert any(call.args[0].kind == "daily" for call in dispatch.await_args_list)


async def test_queued_work_requires_commit_and_survives_lost_wakeup(db, test_user, job_session_factory, monkeypatch):
    user_id = test_user.id
    tasks = BackgroundTasks()
    row = await queue.enqueue_work(db, tasks, "first_pulse_digest", user_id=user_id)
    await db.rollback()
    await tasks()
    assert await db.scalar(select(BackgroundWork)) is None

    row = await queue.enqueue_work(db, None, "first_pulse_digest", user_id=user_id)
    duplicate = await queue.enqueue_work(db, None, "first_pulse_digest", user_id=user_id)
    assert duplicate.id == row.id and duplicate.created_at == row.created_at
    await db.commit()
    dispatch = AsyncMock()
    monkeypatch.setattr(queue, "_dispatch", dispatch)
    summary = await queue.drain_work(session_factory=job_session_factory)
    assert summary["completed"] == 1
    await queue.drain_work(session_factory=job_session_factory)
    dispatch.assert_awaited_once()
    await db.refresh(row)
    assert row.status == "completed"


async def test_lease_reclamation_fences_old_worker_and_caps_retries(db, test_user, job_session_factory, monkeypatch):
    row = await queue.enqueue_work(db, None, "first_pulse", user_id=test_user.id)
    await db.commit()
    now = datetime.now(timezone.utc)
    first = await queue._claim(job_session_factory, row.id, now)
    assert first and not await queue._claim(job_session_factory, row.id, now)
    later = now + queue.LEASE + timedelta(seconds=1)
    second = await queue._claim(job_session_factory, row.id, later)
    assert second and first.token != second.token
    assert not await queue._finish(job_session_factory, first, True, later)
    assert await queue._finish(job_session_factory, second, False, later)
    await db.refresh(row)
    assert row.status == "pending" and row.available_at > later
    dispatch = AsyncMock(side_effect=RuntimeError("private user contents"))
    monkeypatch.setattr(queue, "_dispatch", dispatch)
    await queue.run_work(job_session_factory, row.id, now=row.available_at)
    await db.refresh(row)
    assert row.status == "failed" and row.attempts == 3
    assert not await queue._claim(job_session_factory, row.id, later + timedelta(days=1))

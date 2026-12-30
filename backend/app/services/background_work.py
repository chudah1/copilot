"""Transactional job intents. The HTTP wake-up is optional; the database is authoritative."""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.database import async_session
from app.models import BackgroundWork, Holding, Thesis
from app.services.bounded import bounded_map
from app.services.performance import measure_job

logger = logging.getLogger(__name__)
LEASE = timedelta(minutes=20)
_ATTEMPTS = 3
_KINDS = {"manual", "first_pulse", "first_pulse_digest", "historical_audit", "rebuild", "daily"}


class WorkBusy(RuntimeError):
    """A related job holds the lease. No provider attempt has been made."""


def _utc(value):
    if value is None:
        return None
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _intent(kind, user_id, holding_id, thesis_id, revision, period):
    if kind not in _KINDS or (kind == "daily") != bool(period):
        raise ValueError("Unknown background work or missing day")
    if not (holding_id and thesis_id) and (holding_id or thesis_id or not kind.startswith("first_pulse")):
        raise ValueError("Position work requires a holding and thesis")
    revision = _utc(revision)
    key = f"{kind}:{user_id}:{holding_id}:{thesis_id}:{revision}:{period}"
    now = datetime.now(timezone.utc)
    return dict(key=key, kind=kind, user_id=user_id, holding_id=holding_id, thesis_id=thesis_id,
                revision=revision, period=period, created_at=now, available_at=now)


def _insert(db):
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    return insert(BackgroundWork).on_conflict_do_nothing(index_elements=[BackgroundWork.key])


async def enqueue_daily_batch(db, cases, period):
    values = [_intent("daily", t.user_id, t.holding_id, t.id, t.case_changed_at, period) for t in cases]
    if values:
        await db.execute(_insert(db), values)


async def enqueue_work(db, background_tasks, kind, *, user_id, holding_id=None, thesis_id=None,
                       revision=None, period=None) -> BackgroundWork:
    values = _intent(kind, user_id, holding_id, thesis_id, revision, period)
    await db.flush()
    for _ in range(3):
        row = await db.scalar(_insert(db).values(**values).returning(BackgroundWork))
        if row is not None:
            if background_tasks is not None and settings.run_work_inline:
                factory = async_sessionmaker(db.bind, expire_on_commit=False)
                background_tasks.add_task(run_work, factory, row.id)
            return row
        row = await db.scalar(select(BackgroundWork).where(BackgroundWork.key == values["key"]))
        if row is not None:
            return row
        # A worker finished and released the key between INSERT and SELECT.
    raise RuntimeError("Could not reserve background work")


async def _dispatch(job, factory):
    from app.services.check_now import run_check_now_background, run_first_pulse, run_historical_audit
    if job.thesis_id:
        async with factory() as db:
            thesis = await db.scalar(select(Thesis).join(Holding).where(
                Thesis.id == job.thesis_id, Thesis.user_id == job.user_id,
                Holding.id == job.holding_id, Holding.user_id == job.user_id,
            ))
            if not thesis or not thesis.is_current or _utc(thesis.case_changed_at) != job.revision:
                return
            if job.kind == "historical_audit" and thesis.historical_audit_status in {"ready", "partial", "empty"}:
                return
    if job.kind == "manual":
        await run_check_now_background(job.user_id, job.holding_id, job.thesis_id, session_factory=factory,
                                       revision=job.revision, requested_at=job.created_at)
    elif job.kind in {"first_pulse", "first_pulse_digest"}:
        await run_first_pulse(job.user_id, job.holding_id, session_factory=factory,
                              thesis_id=job.thesis_id, revision=job.revision)
        if job.kind == "first_pulse_digest":
            from app.jobs.digest_builder import build_first_digest_for_user
            await build_first_digest_for_user(job.user_id, session_factory=factory)
    elif job.kind == "historical_audit":
        await run_historical_audit(job.thesis_id, session_factory=factory, revision=job.revision)
    elif job.kind == "rebuild":
        from app.services.decomposition import rebuild_decomposition_for_thesis
        await rebuild_decomposition_for_thesis(job.thesis_id, factory, revision=job.revision)
    elif job.kind == "daily":
        from app.jobs.monitoring_run import process_daily_monitoring
        await process_daily_monitoring(job.thesis_id, factory, job.period, revision=job.revision)
    else:
        raise ValueError("Unsupported work kind")


def _due(now):
    # Running rows become claimable again when the worker's lease expires.
    return BackgroundWork.status.in_(("pending", "running")), BackgroundWork.available_at <= now


async def _claim(factory, row_id, now):
    async with factory() as db:
        row = await db.scalar(
            update(BackgroundWork).where(BackgroundWork.id == row_id, *_due(now))
            .values(status="running", attempts=BackgroundWork.attempts + 1,
                    token=uuid.uuid4().hex, available_at=now + LEASE).returning(BackgroundWork)
        )
        await db.commit()
        return row


async def _finish(factory, job, success, now, *, busy=False):
    # A first pulse and a manual check share a ten-minute provider lease.
    # Wait for it without exhausting all retries in the first three minutes.
    if busy:
        attempts = job.attempts - 1
        retry = True
        available_at = now + timedelta(seconds=30)
    else:
        attempts = job.attempts
        retry = not success and attempts < _ATTEMPTS
        available_at = now + timedelta(minutes=2 ** (attempts - 1)) if retry else now
    state = "pending" if retry else "completed" if success else "failed"
    async with factory() as db:
        result = await db.execute(update(BackgroundWork).where(
            BackgroundWork.id == job.id, BackgroundWork.token == job.token,
            BackgroundWork.status == "running", BackgroundWork.available_at > now,
        ).values(
            status=state, token=None,
            key=job.key if retry or job.kind == "daily" else None,
            available_at=available_at, attempts=attempts,
        ))
        await db.commit()
        return bool(result.rowcount)


async def run_work(factory, row_id, *, now=None):
    job = await _claim(factory, row_id, now or datetime.now(timezone.utc))
    if not job:
        return "skipped"
    success = False
    if job.attempts <= _ATTEMPTS:
        try:
            # Leave time to acknowledge the result before lease expiry.
            async with asyncio.timeout(LEASE.total_seconds() - 30):
                await measure_job(job.kind, _dispatch(job, factory))
            success = True
        except WorkBusy:
            finished = now or datetime.now(timezone.utc)
            if finished < job.created_at + timedelta(minutes=30):
                await _finish(factory, job, False, finished, busy=True)
                return "skipped"
        except Exception as exc:
            logger.warning("Background work %s failed: %s (attempt %d)", job.kind, type(exc).__name__, job.attempts)
    if not await _finish(factory, job, success, now or datetime.now(timezone.utc)):
        return "skipped"
    return "completed" if success else "failed"


async def drain_work(*, session_factory=None):
    factory = session_factory or async_session
    results = []
    # Re-check priority between small batches. Reserve the final batch for
    # the oldest ready jobs so sustained interactive traffic cannot starve daily work.
    for batch in range(6):
        query = select(BackgroundWork.id).where(*_due(datetime.now(timezone.utc)))
        if batch < 5:
            query = query.order_by(BackgroundWork.kind == "daily")
        async with factory() as db:
            ids = list(await db.scalars(query.order_by(BackgroundWork.available_at, BackgroundWork.id).limit(4)))
            workers = 1 if db.get_bind().dialect.name == "sqlite" else 4
        if ids:
            results.extend(await bounded_map(lambda row_id: run_work(factory, row_id), ids, limit=workers))
        if len(ids) < 4:
            break
    completed, failed = results.count("completed"), results.count("failed")
    return {"status": "ok" if not failed else "partial" if completed else "error",
            "completed": completed, "failed": failed, "skipped": results.count("skipped")}


async def purge_old_work():
    from app.services.work_lease import purge_expired_leases
    async with async_session() as db:
        await purge_expired_leases(db, now=datetime.now(timezone.utc))
        await db.execute(delete(BackgroundWork).where(
            BackgroundWork.status.in_(("completed", "failed")),
            BackgroundWork.available_at < datetime.now(timezone.utc) - timedelta(days=14),
        ))
        await db.commit()

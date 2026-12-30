"""Database leases. Callers own the transaction, including on a failed claim."""
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_lease import WorkLease


async def acquire_lease(db: AsyncSession, key: str, *, now: datetime, ttl: timedelta) -> str | None:
    """Commit a winning claim before doing work outside the database."""
    if not key or len(key) > 200:
        raise ValueError("Lease keys must contain 1–200 characters")
    if ttl <= timedelta(0):
        raise ValueError("Lease lifetime must be positive")

    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    values = {"token": uuid4().hex, "acquired_at": now, "expires_at": now + ttl}
    claim = insert(WorkLease).values(key=key, **values).on_conflict_do_update(
        index_elements=[WorkLease.key], set_=values, where=WorkLease.expires_at <= now,
    )
    return await db.scalar(claim.returning(WorkLease.token))


async def owns_lease(db: AsyncSession, key: str, token: str, *, now: datetime) -> bool:
    """Fence the final write: check ownership and publish in the same transaction."""
    owner = (WorkLease.key == key, WorkLease.token == token, WorkLease.expires_at > now)
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE. Take its writer lock until commit/rollback.
        lock = update(WorkLease).where(*owner).values(token=WorkLease.token).returning(WorkLease.token)
    else:
        lock = select(WorkLease.token).where(*owner).with_for_update()
    return await db.scalar(lock.execution_options(synchronize_session=False)) is not None


async def release_lease(db: AsyncSession, key: str, token: str) -> bool:
    """A delayed worker must never release its successor's lease."""
    release = delete(WorkLease).where(WorkLease.key == key, WorkLease.token == token)
    return await db.scalar(release.returning(WorkLease.key)) is not None


async def purge_expired_leases(db: AsyncSession, *, now: datetime) -> int:
    """Remove abandoned keys; reclaiming a key does not require a prior purge."""
    result = await db.execute(delete(WorkLease).where(WorkLease.expires_at <= now))
    return result.rowcount

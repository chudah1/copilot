import asyncio
from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.work_lease import WorkLease
from app.services.work_lease import acquire_lease, owns_lease, purge_expired_leases, release_lease

NOW = datetime(2026, 12, 30, 10, tzinfo=timezone.utc)
TTL = timedelta(minutes=3)
KEY = "monitor:case-1"


@pytest.fixture
async def sessions(tmp_path):
    # A file gives concurrent sessions distinct connections and real writer locks.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'leases.db'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(WorkLease.__table__.create)
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()


async def test_concurrent_claims_have_one_winner_and_an_expired_owner_cannot_publish_or_release(sessions):
    async def claim(at):
        async with sessions.begin() as db:
            return await acquire_lease(db, KEY, now=at, ttl=TTL)

    old, = filter(None, await asyncio.gather(claim(NOW), claim(NOW)))
    assert await claim(NOW + TTL - timedelta(microseconds=1)) is None
    async with sessions.begin() as db:
        assert not await owns_lease(db, KEY, old, now=NOW + TTL)

    winner, = filter(None, await asyncio.gather(claim(NOW + TTL), claim(NOW + TTL)))
    assert winner != old
    async with sessions.begin() as db:
        assert not await owns_lease(db, KEY, old, now=NOW + TTL)
        assert not await release_lease(db, KEY, old)
        assert await owns_lease(db, KEY, winner, now=NOW + TTL)
        assert await release_lease(db, KEY, winner)
        assert not await release_lease(db, KEY, winner)
    assert await claim(NOW + TTL)


async def test_ownership_check_fences_takeover_until_transaction_ends(sessions):
    async with sessions.begin() as db:
        token = await acquire_lease(db, KEY, now=NOW, ttl=TTL)

    async with sessions() as owner, sessions() as contender:
        assert await owns_lease(owner, KEY, token, now=NOW)
        await contender.execute(sa.text("PRAGMA busy_timeout=0"))
        with pytest.raises(sa.exc.OperationalError, match="database is locked"):
            await acquire_lease(contender, KEY, now=NOW + TTL, ttl=TTL)
        await contender.rollback()
        await owner.commit()
        assert await acquire_lease(contender, KEY, now=NOW + TTL, ttl=TTL)


async def test_caller_controls_transactions_and_purge_is_expiry_scoped(sessions):
    async with sessions() as db:
        assert await acquire_lease(db, KEY, now=NOW, ttl=TTL)
        await db.rollback()
    async with sessions.begin() as db:
        assert await acquire_lease(db, KEY, now=NOW, ttl=TTL)
        active = await acquire_lease(db, "other", now=NOW, ttl=2 * TTL)
    async with sessions() as db:
        assert await release_lease(db, "other", active)
        await db.rollback()
    async with sessions.begin() as db:
        assert await purge_expired_leases(db, now=NOW + TTL) == 1
        assert await purge_expired_leases(db, now=NOW + TTL) == 0
        assert await owns_lease(db, "other", active, now=NOW + TTL)


async def test_invalid_claims_are_rejected_before_writing(db):
    for key, ttl in [("", TTL), ("x" * 201, TTL), (KEY, timedelta(0)), (KEY, -TTL)]:
        with pytest.raises(ValueError):
            await acquire_lease(db, key, now=NOW, ttl=ttl)
    assert await acquire_lease(db, "x" * 200, now=NOW, ttl=TTL)


def test_migration_handles_existing_tables_and_downgrades(monkeypatch):
    path = Path(__file__).parents[1] / "alembic/versions/20261230_work_leases.py"
    spec = spec_from_file_location("work_leases", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        assert sa.inspect(conn).get_pk_constraint("work_leases")["constrained_columns"] == ["key"]
        assert sa.inspect(conn).get_indexes("work_leases")[0]["column_names"] == ["expires_at"]
        migration.downgrade()
        assert not sa.inspect(conn).has_table("work_leases")

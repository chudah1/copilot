import logging
import time

from sqlalchemy import select, update

from app.database import async_session
from app.models.broker_connection import BrokerConnection
from app.services.broker_sync import sync_trading212

logger = logging.getLogger(__name__)


async def run_portfolio_sync():
    started = time.monotonic()
    # Older scheduler failures left valid connections in "error". Never retry
    # disconnected credentials. Re-check eligibility after taking the row lock.
    eligible = (
        BrokerConnection.broker_type == "trading212",
        BrokerConnection.status.in_(("active", "error")),
        BrokerConnection.encrypted_api_key.is_not(None),
    )
    async with async_session() as db:
        connections = (await db.scalars(select(BrokerConnection.id).where(*eligible))).all()

    for connection_id in connections:
        async with async_session() as db:
            try:
                conn = await db.scalar(
                    select(BrokerConnection).where(BrokerConnection.id == connection_id, *eligible)
                    .with_for_update(skip_locked=True)
                )
                if conn is None:
                    continue
                holdings = await sync_trading212(db, conn)
                await db.commit()
                logger.info("Synced %s positions for connection %s", len(holdings), connection_id)
            except Exception as exc:
                # Never commit a partially imported portfolio when recording a failure.
                await db.rollback()
                status = "disconnected" if isinstance(exc, PermissionError) else "error"
                await db.execute(
                    update(BrokerConnection).where(BrokerConnection.id == connection_id, *eligible)
                    .values(status=status)
                )
                await db.commit()
                logger.warning("Trading 212 sync failed for %s (%s)", connection_id, type(exc).__name__)

    elapsed = time.monotonic() - started
    logger.info("Portfolio sync job complete — %d connections checked in %.1fs", len(connections), elapsed)

"""One Trading 212 import path for manual and scheduled syncs."""
from datetime import datetime, timezone
import logging
import uuid

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.broker_connection import BrokerConnection
from app.models.holding import Holding
from app.services.bounded import bounded_map
from app.services.encryption import decrypt, encrypt
from app.services.market_data import detect_native_currency, fetch_company_overview
from app.services.onboarding import mark_portfolio_connected
from app.services.trading212 import Trading212Client, Trading212Position, canonical_ticker, detect_trading212_base_url
from app.services.valuation import apply_broker_position, copy_valuation

logger = logging.getLogger(__name__)


class ListingConflict(ValueError):
    """Two holdings would otherwise share a price or overwrite each other."""


async def connect_trading212(
    db: AsyncSession, user_id: uuid.UUID, base_url: str, auth_header: str,
) -> BrokerConnection:
    """An import retry with the same verified credentials is not a new account."""
    credentials = f"{base_url}\n{auth_header}"
    previous = await db.scalars(select(BrokerConnection).where(
        BrokerConnection.user_id == user_id,
        BrokerConnection.broker_type == "trading212",
        BrokerConnection.encrypted_api_key.is_not(None),
    ).order_by(BrokerConnection.last_synced_at.desc().nulls_last()))
    for connection in previous:
        try:
            stored = decrypt(connection.encrypted_api_key)
        except InvalidToken:
            continue
        if stored in (credentials, auth_header):
            connection.status = "active"
            connection.encrypted_api_key = encrypt(credentials)
            return connection
    connection = BrokerConnection(
        user_id=user_id, broker_type="trading212", encrypted_api_key=encrypt(credentials), status="active",
    )
    db.add(connection)
    return connection


async def match_holdings(db: AsyncSession, user_id: uuid.UUID, tickers: list[str]) -> dict[str, Holding]:
    """Match legacy raw symbols too, without changing existing IDs or saved links."""
    wanted = set()
    for ticker in tickers:
        key = canonical_ticker(ticker)
        if not key or len(key) > 20:
            raise ListingConflict("Check the ticker. It must be between 1 and 20 characters.")
        if key in wanted:
            raise ListingConflict(f"More than one position matches {key}. Check the listings before importing.")
        wanted.add(key)
    matches = {}
    for holding in await db.scalars(select(Holding).where(Holding.user_id == user_id)):
        key = canonical_ticker(holding.ticker)
        if key not in wanted:
            continue
        if key in matches:
            raise ListingConflict(f"More than one saved position matches {key}. Check your portfolio before importing.")
        matches[key] = holding
    return matches


async def sync_trading212(db: AsyncSession, connection: BrokerConnection) -> list[Holding]:
    """Stage a complete snapshot. The caller commits only after all positions succeed."""
    if not connection.encrypted_api_key or connection.status == "disconnected":
        raise PermissionError("Reconnect Trading 212.")
    stored = decrypt(connection.encrypted_api_key)
    if "\n" in stored:
        base_url, auth_header = stored.split("\n", 1)
    else:
        auth_header = stored
        base_url = await detect_trading212_base_url(auth_header)
        if not base_url:
            raise PermissionError("Reconnect Trading 212.")

    positions = await Trading212Client(auth_header=auth_header, base_url=base_url).fetch_positions()
    matched = await match_holdings(db, connection.user_id, [p.ticker for p in positions])
    disconnected = set(await db.scalars(select(BrokerConnection.id).where(
        BrokerConnection.user_id == connection.user_id,
        BrokerConnection.broker_type == "trading212",
        BrokerConnection.status == "disconnected",
    )))
    now = datetime.now(timezone.utc)
    # Validate every listing before dispatching work. Workers only see transient
    # holdings, never the caller's session or its attached rows.
    pending = []
    for pos in positions:
        ticker = canonical_ticker(pos.ticker)
        holding = matched.get(ticker)
        if holding is not None:
            if holding.broker_connection_id not in (None, connection.id) and holding.broker_connection_id not in disconnected:
                raise ListingConflict(f"{ticker} is already linked to another broker connection.")
            if holding.isin and pos.isin and holding.isin != pos.isin:
                raise ListingConflict(f"The broker's identifier for {ticker} has changed. Check the listing before syncing.")
        draft = Holding(
            user_id=connection.user_id, ticker=ticker,
            name=holding.name if holding is not None else pos.name or ticker,
            sector=holding.sector if holding is not None else None,
            geography=holding.geography if holding is not None else None,
        )
        pending.append((pos, draft))

    async def prepare(item: tuple[Trading212Position, Holding]) -> Holding:
        pos, holding = item
        ticker = holding.ticker
        currency = pos.native_currency
        if not holding.sector or not holding.geography or not currency:
            try:
                info = await fetch_company_overview(ticker)
            except Exception:
                logger.warning("Broker metadata unavailable for %s", ticker)
                info = None
            if info:
                currency = currency or info.get("currency")
                if not holding.sector and info.get("sector") != "Unknown":
                    holding.sector = info.get("sector")
                if not holding.geography and info.get("country") != "Unknown":
                    holding.geography = info.get("country")
                if holding.name == ticker and info.get("name"):
                    holding.name = info["name"]
        await apply_broker_position(
            holding, quantity=pos.quantity, native_price=pos.current_price,
            native_avg_cost=pos.average_price, native_currency=currency or detect_native_currency(pos.ticker),
            wallet_currency=pos.wallet_currency, wallet_cost=pos.wallet_cost,
            wallet_value=pos.wallet_value, now=now,
        )
        return holding

    drafts = await bounded_map(prepare, pending, limit=4)
    synced = []
    for pos, draft in zip(positions, drafts, strict=True):
        holding = matched.get(draft.ticker)
        if holding is None:
            holding = draft
            db.add(holding)
        else:
            copy_valuation(holding, draft)
            holding.name, holding.sector, holding.geography = draft.name, draft.sector, draft.geography
        holding.broker_connection_id = connection.id
        holding.broker_ticker = pos.ticker
        holding.isin = pos.isin or holding.isin
        synced.append(holding)

    if synced:
        await mark_portfolio_connected(db, connection.user_id)
    if "\n" not in stored:
        connection.encrypted_api_key = encrypt(f"{base_url}\n{auth_header}")
    connection.last_synced_at = now
    connection.status = "active"
    return synced

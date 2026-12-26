import logging
import uuid
from datetime import datetime, time, timezone

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, UploadFile, File, status
from sqlalchemy import select, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.limiter import limiter
from app.services.case_research import research_metadata
from app.database import get_db
from app.config import settings
from app.dependencies import get_current_user
from app.models.broker_connection import BrokerConnection
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.models.user import User
from app.schemas.broker_connection import ConnectBrokerRequest, BrokerConnectionResponse
from app.schemas.onboarding import DraftItemResponse, DraftStatusResponse
from app.schemas.holding import (
    ConvictionLogEntryResponse,
    ConvictionLogResponse,
    HoldingResponse,
    ManualHoldingRequest,
    ManualNoteRequest,
    PortfolioPulseResponse,
    PortfolioSummary,
    PortfolioTrendResponse,
    PriceHistoryEvent,
    PriceHistoryResponse,
    PricePoint,
    PriorityHoldingSummary,
    SimulateTradeRequest,
    SimulateTradeResponse,
    UpcomingEarningsResponse,
)
from app.services.broker_sync import ListingConflict, connect_trading212, match_holdings, sync_trading212
from app.services.trading212 import build_auth_header, canonical_ticker, detect_trading212_base_url
from app.services.csv_parser import parse_csv_detailed
from app.services.market_data import detect_native_currency, fetch_company_overview, fetch_live_quote
from app.services.quote_units import normalize_currency
from app.services.display_currency import (
    get_display_currency_context,
    get_fx_quote,
    serialize_holding,
    serialize_holdings,
)
from app.services.valuation import ValuationUnavailable, apply_broker_position, refresh_holding_price, to_account_value

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])
_REAL_DATETIME = datetime


async def _enrich_holding_metadata(
    ticker: str,
    *,
    name: str,
    sector: str | None = None,
    geography: str | None = None,
    currency: str | None = None,
) -> tuple[str, str | None, str | None, str | None]:
    """Keep explicit cost units; fill missing currency from a verified listing."""
    enriched_name = name
    enriched_sector = sector
    enriched_geography = geography
    provider_currency = None
    try:
        overview = await fetch_company_overview(ticker)
        if overview:
            if not enriched_sector and overview["sector"] != "Unknown":
                enriched_sector = overview["sector"]
            if not enriched_geography and overview["country"] != "Unknown":
                enriched_geography = overview["country"]
            if enriched_name == ticker and overview["name"] != ticker:
                enriched_name = overview["name"]
            provider_currency = overview.get("currency")
    except Exception:
        logger.warning("Could not look up %s for import", ticker)
    if not currency and not provider_currency:
        quote = await fetch_live_quote(ticker)
        provider_currency = quote.currency if quote else None
    if currency and provider_currency and normalize_currency(currency) != normalize_currency(provider_currency):
        raise HTTPException(422, f"{ticker} trades in {provider_currency}. Check the listing and average cost currency.")
    native_currency = currency or provider_currency or detect_native_currency(ticker)
    return enriched_name, enriched_sector, enriched_geography, native_currency


async def _import_holding(
    holding: Holding, quantity: float, cost: float, currency: str | None, *, average_cost_gbp: float | None = None,
) -> None:
    try:
        await apply_broker_position(
            holding, quantity=quantity, native_price=None, native_avg_cost=cost, native_currency=currency,
            average_cost_gbp=average_cost_gbp,
        )
    except ValuationUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    try:
        await refresh_holding_price(holding)
    except Exception:
        logger.warning("Could not fetch initial price for %s", holding.ticker, exc_info=True)


@router.get("/search")
@limiter.limit("30/minute")
async def search_tickers(request: Request, q: str):
    """Proxy Yahoo Finance ticker search for the manual add holding flow."""
    if not q or len(q.strip()) < 1:
        return []
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                "https://query2.finance.yahoo.com/v1/finance/search",
                params={"q": q, "quotesCount": 10, "newsCount": 0, "enableFuzzyQuery": "false"},
                headers={"User-Agent": "Mozilla/5.0"},
            )
        if not r.is_success:
            return []
        quotes = r.json().get("quotes", [])
        return [
            {
                "ticker": item["symbol"],
                "name": item.get("longname") or item.get("shortname") or item["symbol"],
                "exchange": item.get("exchange", ""),
            }
            for item in quotes
            if item.get("quoteType") in ("EQUITY", "ETF")
        ][:8]
    except Exception:
        return []


def _age_in_days(timestamp: datetime) -> int:
    normalized = timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - normalized).days


def _days_until(timestamp: datetime) -> int:
    normalized = timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=timezone.utc)
    return (normalized.date() - datetime.now(timezone.utc).date()).days


def _holding_value(holding: Holding) -> float:
    cost = float(holding.quantity) * float(holding.average_cost_basis)
    return float(holding.current_value) if holding.current_value is not None else cost


def _is_monitorable(thesis: Thesis | None) -> bool:
    if thesis is None or thesis.status not in {"draft", "active", "needs_review"}:
        return False

    interpretation = thesis.interpretation or {}
    monitorability = interpretation.get("monitorability")
    if monitorability in {"high", "medium"}:
        return True

    watch_hints = interpretation.get("watch_hints")
    if isinstance(watch_hints, list) and len(watch_hints) > 0:
        return True

    if thesis.must_remain_true and thesis.what_would_change_my_mind:
        return True

    return False


def _priority_reason(holding: Holding, thesis: Thesis | None, thesis_age_days: int | None) -> tuple[str, str] | None:
    if thesis is None or thesis.status not in {"draft", "active", "needs_review"}:
        return ("critical", "No active thesis yet for this position.")

    if thesis.status == "needs_review":
        return ("high", "This thesis has been flagged for review.")

    if thesis_age_days is not None and thesis_age_days > 90:
        return ("high", "This thesis is stale and has not been reviewed in over 90 days.")

    if not _is_monitorable(thesis):
        return ("medium", "This reason is too vague to monitor well.")

    if thesis.confidence == "low":
        return ("medium", "Position size may not match your stated confidence.")

    return None


def _monitoring_status_message(*, holdings_with_current_theses_count: int) -> tuple[bool, str]:
    if not settings.enable_scheduler:
        return False, "Monitoring is disabled in this environment."
    if holdings_with_current_theses_count == 0:
        return True, "Monitoring is on, but we need at least one written thesis before there's anything to compare news against."
    return True, "We check your theses each morning and email a weekly digest on Sunday."


def _broker_error(exc: Exception) -> HTTPException:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 403:
        return HTTPException(403, "Allow read access to your account summary and portfolio in Trading 212.")
    return HTTPException(503, "Could not read your Trading 212 account. Try again shortly.")


@router.post("/connect", response_model=BrokerConnectionResponse, status_code=status.HTTP_201_CREATED)
async def connect_broker(
    body: ConnectBrokerRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.broker_type != "trading212":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only trading212 is supported")

    auth_header = build_auth_header(body.api_key, body.api_secret)
    try:
        base_url = await detect_trading212_base_url(auth_header)
    except (httpx.HTTPError, ValueError) as exc:
        raise _broker_error(exc) from exc
    if base_url is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credentials not accepted by Trading 212. Check you copied the full key and secret, and that they're from the correct account (live or practice).",
        )

    connection = await connect_trading212(db, current_user.id, base_url, auth_header)
    await db.commit()
    await db.refresh(connection)
    return connection


@router.post("/sync/{connection_id}", response_model=list[HoldingResponse])
async def sync_broker(
    connection_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(BrokerConnection).where(
            BrokerConnection.id == connection_id,
            BrokerConnection.user_id == current_user.id,
            BrokerConnection.broker_type == "trading212",
        ).with_for_update()
    )
    connection = result.scalar_one_or_none()
    if connection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connection not found")

    try:
        synced_holdings = await sync_trading212(db, connection)
        await db.commit()
    except PermissionError:
        await db.rollback()
        await db.execute(update(BrokerConnection).where(BrokerConnection.id == connection_id).values(status="disconnected"))
        await db.commit()
        raise HTTPException(400, "Trading 212 rejected these credentials. Reconnect your account.") from None
    except ListingConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValuationUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise _broker_error(exc) from exc

    display = await get_display_currency_context(current_user)
    return serialize_holdings(synced_holdings, display)


@router.get("/holdings", response_model=list[HoldingResponse])
async def list_holdings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Holding)
        .where(Holding.user_id == current_user.id)
        .order_by(Holding.current_value.desc().nulls_last())
    )
    holdings = result.scalars().all()
    display = await get_display_currency_context(current_user)
    return serialize_holdings(list(holdings), display)


@router.get("/holdings/unthesised", response_model=list[HoldingResponse])
async def list_unthesised_holdings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    holdings_result = await db.execute(
        select(Holding).where(Holding.user_id == current_user.id)
    )
    holdings = holdings_result.scalars().all()

    if not holdings:
        return []

    holding_ids = [h.id for h in holdings]
    theses_result = await db.execute(
        select(Thesis.holding_id)
        .where(
            Thesis.holding_id.in_(holding_ids),
            Thesis.user_id == current_user.id,
            Thesis.status.in_(["draft", "active", "needs_review"]),
        )
        .distinct()
    )
    holdings_with_thesis = {row[0] for row in theses_result.all()}

    unthesised = [h for h in holdings if h.id not in holdings_with_thesis]
    unthesised.sort(key=_holding_value, reverse=True)
    display = await get_display_currency_context(current_user)
    return serialize_holdings(unthesised, display)


@router.post("/holdings", response_model=HoldingResponse, status_code=status.HTTP_201_CREATED)
async def add_manual_holding(
    body: ManualHoldingRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        existing = await match_holdings(db, current_user.id, [body.ticker])
    except ListingConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{body.ticker.upper()} is already in your portfolio.",
        )

    enriched_name, enriched_sector, enriched_geography, native_currency = await _enrich_holding_metadata(
        body.ticker,
        name=body.name,
        sector=body.sector,
        geography=body.geography,
        currency=body.currency,
    )

    holding = Holding(
        user_id=current_user.id,
        ticker=canonical_ticker(body.ticker),
        name=enriched_name,
        exchange=body.exchange,
        sector=enriched_sector,
        geography=enriched_geography,
        asset_class=body.asset_class,
    )
    db.add(holding)

    await _import_holding(holding, body.quantity, body.average_cost_basis, native_currency)

    from app.services.onboarding import mark_portfolio_connected
    await mark_portfolio_connected(db, current_user.id)
    await db.commit()
    await db.refresh(holding)

    # No auto-draft on import — the user writes their own reason; AI help is opt-in.
    display = await get_display_currency_context(current_user)
    return serialize_holding(holding, display)


@router.post("/holdings/enrich", response_model=list[HoldingResponse])
async def enrich_holdings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Backfill company details without reinterpreting a holding's purchase cost."""
    result = await db.execute(
        select(Holding).where(Holding.user_id == current_user.id)
    )
    holdings = result.scalars().all()
    updated = []

    for h in holdings:
        try:
            overview = await fetch_company_overview(h.ticker)
            if not overview:
                continue
            changed = False
            if not h.sector and overview["sector"] != "Unknown":
                h.sector = overview["sector"]
                changed = True
            if not h.geography and overview["country"] != "Unknown":
                h.geography = overview["country"]
                changed = True
            if h.name == h.ticker and overview["name"] != h.ticker:
                h.name = overview["name"]
                changed = True

            if changed:
                updated.append(h)
        except Exception:
            continue

    await db.commit()
    for h in updated:
        await db.refresh(h)
    display = await get_display_currency_context(current_user)
    return serialize_holdings(updated, display)


@router.post("/upload-csv", response_model=list[HoldingResponse], status_code=status.HTTP_201_CREATED)
async def upload_csv(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a .csv file")

    content = await file.read()
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    try:
        parsed, diag = parse_csv_detailed(text)
        matched = await match_holdings(db, current_user.id, [p.ticker for p in parsed])
    except ListingConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not parsed:
        if diag.skipped_bad_numbers > 0:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Found {diag.skipped_bad_numbers} row(s), but couldn't read the quantity or "
                    "average cost as numbers. Check those columns hold plain numbers (no currency "
                    "symbols or commas)."
                ),
            )
        raise HTTPException(status_code=400, detail="No holdings found in CSV. Check the format.")

    created = []
    for p in parsed:
        ticker = canonical_ticker(p.ticker)
        holding = matched.get(ticker)
        if holding and holding.isin and p.isin and holding.isin != p.isin:
            raise HTTPException(409, f"The identifier for {ticker} differs from your saved position.")

        enriched_name, enriched_sector, enriched_geography, native_currency = await _enrich_holding_metadata(
            p.ticker,
            name=p.name,
            currency=p.currency,
        )

        if holding:
            holding.name = enriched_name
            if enriched_sector:
                holding.sector = enriched_sector
            if enriched_geography:
                holding.geography = enriched_geography
        else:
            holding = Holding(
                user_id=current_user.id,
                ticker=ticker,
                name=enriched_name,
                sector=enriched_sector,
                geography=enriched_geography,
            )
            db.add(holding)

        holding.isin = p.isin or holding.isin
        await _import_holding(
            holding, p.quantity, p.average_cost_basis, native_currency, average_cost_gbp=p.average_cost_gbp,
        )

        created.append(holding)

    from app.services.onboarding import mark_portfolio_connected
    await mark_portfolio_connected(db, current_user.id)
    await db.commit()
    for h in created:
        await db.refresh(h)

    # No auto-draft on import — the user writes their own reason; AI help is opt-in.
    display = await get_display_currency_context(current_user)
    return serialize_holdings(created, display)


@router.get("/live-prices")
async def live_prices(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return fresh market prices for all holdings, bypassing the DB snapshot.

    Prices remain in each instrument's native currency. Market values are first
    normalised to the GBP account currency, then converted to the user's selected
    portfolio currency for display.
    """
    result = await db.execute(
        select(Holding).where(Holding.user_id == current_user.id)
    )
    holdings = result.scalars().all()
    display = await get_display_currency_context(current_user)

    import asyncio as _asyncio

    async def _price_for(holding: Holding) -> dict | None:
        quote = await fetch_live_quote(holding.ticker)
        if not quote or quote.currency != normalize_currency(holding.currency):
            return None
        current_value_gbp = await to_account_value(
            holding.quantity, quote.price, native_currency=quote.currency, ticker=holding.ticker
        )
        return {
            "ticker": holding.ticker,
            "current_price": quote.price,
            "current_value": display.convert_from_gbp(current_value_gbp),
            "currency": quote.currency,
            "portfolio_currency": display.portfolio_currency,
            "preferred_currency": display.requested_currency,
            "fx_unavailable": display.fx_unavailable or current_value_gbp is None,
        }

    prices = await _asyncio.gather(*[_price_for(h) for h in holdings])
    return [p for p in prices if p is not None]


@router.get("/pulse", response_model=PortfolioPulseResponse)
async def portfolio_pulse(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.pulse import compute_portfolio_pulse
    from app.services.digest_schedule import eligible_from, next_run

    pulses, next_digest_at = await compute_portfolio_pulse(current_user.id, db)
    earliest = await eligible_from(db, current_user, datetime.now(timezone.utc))
    if earliest is None:
        next_digest_at = None
    elif earliest > next_digest_at:
        next_digest_at = next_run(earliest)
    return PortfolioPulseResponse(
        pulses=[
            {
                "holding_id": p.holding_id,
                "ticker": p.ticker,
                "name": p.name,
                "pulse_status": p.pulse_status,
                "pulse_basis": p.pulse_basis,
                "reason": p.reason,
                "assumption_label": p.assumption_label,
                "latest_event_summary": p.latest_event_summary,
                "days_since_thesis_update": p.days_since_thesis_update,
                "has_thesis": p.has_thesis,
                "latest_event_at": p.latest_event_at,
                "urgency_score": p.urgency_score,
                "pnl_pct": p.pnl_pct,
                "last_checked_at": p.last_checked_at,
                "recent_event_count": p.recent_event_count,
                "unresolved_event_count": p.unresolved_event_count,
                "sources_count": p.sources_count,
                "coverage_status": p.coverage_status,
                "last_check_now_at": p.last_check_now_at,
                "last_check_now_status": p.last_check_now_status,
                "last_check_now_events": p.last_check_now_events,
            }
            for p in pulses
        ],
        next_digest_at=next_digest_at,
    )


@router.get("/draft-status", response_model=DraftStatusResponse)
async def draft_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from collections import Counter
    from app.models.onboarding_draft import OnboardingDraft

    result = await db.execute(
        select(OnboardingDraft, Holding, Thesis)
        .join(Holding, OnboardingDraft.holding_id == Holding.id)
        .outerjoin(Thesis, OnboardingDraft.thesis_id == Thesis.id)
        .where(OnboardingDraft.user_id == current_user.id)
        .order_by(OnboardingDraft.created_at.desc())
        .limit(50)
    )
    rows = result.all()

    drafts = [
        DraftItemResponse(
            draft_id=draft.id,
            holding_id=draft.holding_id,
            ticker=holding.ticker,
            name=holding.name,
            status=draft.status,
            thesis_id=draft.thesis_id,
            why_own_it=thesis.why_own_it if thesis else None,
            must_remain_true=thesis.must_remain_true if thesis else None,
            what_would_change_my_mind=thesis.what_would_change_my_mind if thesis else None,
        )
        for draft, holding, thesis in rows
    ]

    counts = Counter(d.status for d in drafts)
    return DraftStatusResponse(
        total=len(drafts),
        ready=counts["ready"],
        pending=counts["pending"],
        failed=counts["failed"],
        reviewed=counts["reviewed"],
        drafts=drafts,
    )


@router.get("/upcoming-earnings", response_model=list[UpcomingEarningsResponse])
async def upcoming_earnings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    holdings_result = await db.execute(
        select(Holding)
        .where(Holding.user_id == current_user.id)
        .order_by(Holding.current_value.desc().nulls_last())
    )
    holdings = holdings_result.scalars().all()
    if not holdings:
        return []

    from app.services.earnings_service import get_or_refresh_earnings

    upcoming: list[UpcomingEarningsResponse] = []
    for holding in holdings:
        try:
            report_date = await get_or_refresh_earnings(db, holding.ticker)
        except Exception:
            continue

        if report_date is None:
            continue

        days_until = _days_until(report_date)
        if days_until < 0:
            continue  # Already passed

        upcoming.append(
            UpcomingEarningsResponse(
                holding_id=holding.id,
                ticker=holding.ticker,
                name=holding.name,
                report_date=report_date,
                days_until=days_until,
            )
        )

    await db.commit()
    upcoming.sort(key=lambda item: item.report_date)
    return upcoming[:10]


@router.get("/summary", response_model=PortfolioSummary)
async def portfolio_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    holdings_result = await db.execute(
        select(Holding).where(Holding.user_id == current_user.id)
    )
    holdings = holdings_result.scalars().all()

    total_value = 0.0
    total_cost = 0.0
    sector_totals: dict[str, float] = {}
    geography_totals: dict[str, float] = {}

    holding_ids = []
    holdings_with_current_theses = set()
    theses_active = 0
    theses_need_review = 0
    stale_theses_count = 0
    thesis_coverage_value = 0.0
    monitorable_coverage_value = 0.0
    attention_candidates: list[tuple[int, float, PriorityHoldingSummary]] = []
    latest_by_holding: dict[uuid.UUID, Thesis] = {}
    holdings_by_id = {holding.id: holding for holding in holdings}

    for h in holdings:
        cost = float(h.quantity) * float(h.average_cost_basis)
        value = _holding_value(h)
        total_cost += cost
        total_value += value

        sector = h.sector or "Unknown"
        geography = h.geography or "Unknown"
        sector_totals[sector] = sector_totals.get(sector, 0.0) + value
        geography_totals[geography] = geography_totals.get(geography, 0.0) + value

        holding_ids.append(h.id)

    if holding_ids:
        theses_result = await db.execute(
            select(Thesis).where(
                Thesis.holding_id.in_(holding_ids),
                Thesis.user_id == current_user.id,
            )
            .order_by(Thesis.created_at.desc())
        )
        theses = theses_result.scalars().all()

        for thesis in theses:
            latest_by_holding.setdefault(thesis.holding_id, thesis)

        for thesis in latest_by_holding.values():
            if thesis.status in {"draft", "active", "needs_review"}:
                holdings_with_current_theses.add(thesis.holding_id)
                matched_holding = holdings_by_id.get(thesis.holding_id)
                if matched_holding is not None:
                    thesis_coverage_value += _holding_value(matched_holding)
                    if _is_monitorable(thesis):
                        monitorable_coverage_value += _holding_value(matched_holding)
            thesis_age_days = _age_in_days(thesis.updated_at)
            if thesis.status == "active" and thesis_age_days <= 90:
                theses_active += 1
            elif thesis.status == "needs_review" or (
                thesis.status in {"draft", "active"} and thesis_age_days > 90
            ):
                theses_need_review += 1
            if thesis.status in {"draft", "active", "needs_review"} and thesis_age_days > 90:
                stale_theses_count += 1

    theses_missing = len(holdings) - len(holdings_with_current_theses)
    unmonitored_holdings_count = 0
    conviction_mismatch_count = 0

    sorted_holdings = sorted(holdings, key=_holding_value, reverse=True)
    top_3_value = sum(_holding_value(holding) for holding in sorted_holdings[:3])
    top_3_concentration_pct = round((top_3_value / total_value * 100), 2) if total_value > 0 else 0.0

    for index, holding in enumerate(sorted_holdings):
        thesis = latest_by_holding.get(holding.id)
        if not _is_monitorable(thesis):
            unmonitored_holdings_count += 1
        if index < 3 and (thesis is None or thesis.confidence == "low" or not _is_monitorable(thesis)):
            conviction_mismatch_count += 1

        thesis_age_days = _age_in_days(thesis.updated_at) if thesis is not None else None
        priority = _priority_reason(holding, thesis, thesis_age_days)
        if priority is None:
            continue
        priority_label, reason = priority
        score = {"critical": 3, "high": 2, "medium": 1}[priority_label]
        attention_candidates.append(
            (
                score,
                _holding_value(holding),
                PriorityHoldingSummary(
                    holding_id=holding.id,
                    ticker=holding.ticker,
                    name=holding.name,
                    reason=reason,
                    priority=priority_label,
                ),
            )
        )

    total_pnl = total_value - total_cost
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0

    def to_pct(totals: dict[str, float]) -> dict[str, float]:
        grand = sum(totals.values())
        if grand == 0:
            return {k: 0.0 for k in totals}
        return {k: round(v / grand * 100, 2) for k, v in totals.items()}

    attention_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    attention_queue = [item[2] for item in attention_candidates[:3]]
    monitoring_ready, monitoring_message = _monitoring_status_message(
        holdings_with_current_theses_count=len(holdings_with_current_theses),
    )

    thesis_cov = round((thesis_coverage_value / total_value * 100), 2) if total_value > 0 else 0.0
    monitorable_cov = round((monitorable_coverage_value / total_value * 100), 2) if total_value > 0 else 0.0
    display = await get_display_currency_context(current_user)

    # Lazy snapshot: create one per user per day
    from app.models.portfolio_snapshot import PortfolioSnapshot
    today = datetime.now(timezone.utc).date()
    existing_snap = await db.execute(
        select(PortfolioSnapshot).where(
            PortfolioSnapshot.user_id == current_user.id,
            PortfolioSnapshot.snapshot_date == today,
        )
    )
    if existing_snap.scalar_one_or_none() is None and len(holdings) > 0:
        snap = PortfolioSnapshot(
            user_id=current_user.id,
            snapshot_date=today,
            total_value=total_value,
            total_cost=total_cost,
            top_3_concentration_pct=top_3_concentration_pct,
            thesis_coverage_pct=thesis_cov,
            monitorable_pct=monitorable_cov,
            unmonitored_count=unmonitored_holdings_count,
            holdings_count=len(holdings),
        )
        db.add(snap)
        try:
            await db.commit()
        except Exception:
            await db.rollback()

    return PortfolioSummary(
        total_value=display.convert_from_gbp(total_value) or 0.0,
        total_cost=display.convert_from_gbp(total_cost) or 0.0,
        total_pnl=display.convert_from_gbp(total_pnl) or 0.0,
        total_pnl_pct=total_pnl_pct,
        portfolio_currency=display.portfolio_currency,
        preferred_currency=display.requested_currency,
        fx_unavailable=display.fx_unavailable,
        holdings_count=len(holdings),
        theses_active=theses_active,
        theses_need_review=theses_need_review,
        theses_missing=theses_missing,
        top_3_concentration_pct=top_3_concentration_pct,
        thesis_coverage_pct=thesis_cov,
        monitorable_thesis_coverage_pct=monitorable_cov,
        stale_theses_count=stale_theses_count,
        unmonitored_holdings_count=unmonitored_holdings_count,
        conviction_mismatch_count=conviction_mismatch_count,
        monitoring_ready=monitoring_ready,
        monitoring_message=monitoring_message,
        sector_breakdown=to_pct(sector_totals),
        geography_breakdown=to_pct(geography_totals),
        attention_queue=attention_queue,
    )


@router.get("/summary/trend", response_model=PortfolioTrendResponse)
async def portfolio_trend(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.portfolio_snapshot import PortfolioSnapshot
    today = datetime.now(timezone.utc).date()
    result = await db.execute(
        select(PortfolioSnapshot).where(
            PortfolioSnapshot.user_id == current_user.id,
            PortfolioSnapshot.snapshot_date < today,
        ).order_by(PortfolioSnapshot.snapshot_date.desc()).limit(1)
    )
    snap = result.scalar_one_or_none()
    if snap is None:
        return PortfolioTrendResponse()
    from app.models.monitoring_event import MonitoringEvent

    snapshot_start = _REAL_DATETIME.combine(snap.snapshot_date, time.min, tzinfo=timezone.utc)
    active_thesis_ids = select(Thesis.id).where(
        Thesis.user_id == current_user.id,
        Thesis.status.in_(["active", "draft", "needs_review"]),
    )
    event_count = await db.scalar(
        select(func.count(MonitoringEvent.id)).where(
            MonitoringEvent.thesis_id.in_(active_thesis_ids),
            MonitoringEvent.created_at >= snapshot_start,
        )
    )
    return PortfolioTrendResponse(
        snapshot_date=snap.snapshot_date.isoformat(),
        new_event_count=event_count or 0,
        top_3_concentration_pct=float(snap.top_3_concentration_pct),
        thesis_coverage_pct=float(snap.thesis_coverage_pct),
        monitorable_pct=float(snap.monitorable_pct),
        unmonitored_count=snap.unmonitored_count,
        holdings_count=snap.holdings_count,
    )


@router.post("/simulate", response_model=SimulateTradeResponse)
async def simulate_trade(
    body: SimulateTradeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.simulation import simulate_trade as run_simulation

    try:
        matched = await match_holdings(db, current_user.id, [body.ticker])
    except ListingConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    ticker = canonical_ticker(body.ticker)
    existing_holding = matched.get(ticker)
    native_currency = existing_holding.currency if existing_holding else None
    if not native_currency:
        try:
            overview = await fetch_company_overview(body.ticker)
            native_currency = overview.get("currency") if overview else None
        except Exception:
            native_currency = None
    native_currency = native_currency or detect_native_currency(body.ticker)
    if not native_currency:
        raise HTTPException(503, f"Could not verify the trading currency for {body.ticker}. Check the listing and try again.")

    # The user enters the share price quoted by the market. Convert that native
    # price to the stable GBP calculation currency before running the simulator.
    native_quote = await get_fx_quote(native_currency, "GBP")
    if native_quote is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Could not convert {native_currency} to GBP right now. Try again shortly.",
        )
    price_in_gbp = body.price_per_share * native_quote.rate
    result = await run_simulation(
        user_id=current_user.id,
        ticker=ticker,
        quantity=body.quantity,
        price_per_share=price_in_gbp,
        db=db,
    )
    display = await get_display_currency_context(current_user)
    return SimulateTradeResponse(
        ticker=result.ticker,
        name=result.name,
        simulated_quantity=result.simulated_quantity,
        simulated_price=body.price_per_share,
        simulated_value=display.convert_from_gbp(result.simulated_value) or 0.0,
        simulated_currency=native_currency,
        portfolio_currency=display.portfolio_currency,
        preferred_currency=display.requested_currency,
        fx_unavailable=display.fx_unavailable,
        before={
            "total_value": display.convert_from_gbp(result.before.total_value) or 0.0,
            "total_cost": display.convert_from_gbp(result.before.total_cost) or 0.0,
            "holdings_count": result.before.holdings_count,
            "top_3_concentration_pct": result.before.top_3_concentration_pct,
            "sector_breakdown": result.before.sector_breakdown,
        },
        after={
            "total_value": display.convert_from_gbp(result.after.total_value) or 0.0,
            "total_cost": display.convert_from_gbp(result.after.total_cost) or 0.0,
            "holdings_count": result.after.holdings_count,
            "top_3_concentration_pct": result.after.top_3_concentration_pct,
            "sector_breakdown": result.after.sector_breakdown,
        },
        warnings=[
            {"warning_type": w.warning_type, "message": w.message}
            for w in result.warnings
        ],
    )


@router.delete("/holdings/{holding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_holding(
    holding_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Holding).where(Holding.id == holding_id, Holding.user_id == current_user.id)
    )
    holding = result.scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    from app.models.monitoring_event import MonitoringEvent
    from app.models.conviction_log_entry import ConvictionLogEntry
    from app.models.quarterly_review_response import QuarterlyReviewResponse

    # Delete in dependency order; Thesis/MonitoringEvent sub-relations cascade automatically
    for model, col in [
        (QuarterlyReviewResponse, QuarterlyReviewResponse.holding_id),
        (MonitoringEvent, MonitoringEvent.holding_id),
        (ConvictionLogEntry, ConvictionLogEntry.holding_id),
    ]:
        rows = await db.execute(select(model).where(col == holding_id))
        for row in rows.scalars().all():
            await db.delete(row)

    theses = await db.execute(select(Thesis).where(Thesis.holding_id == holding_id))
    for thesis in theses.scalars().all():
        await db.delete(thesis)

    await db.delete(holding)
    await db.commit()


@router.get("/holdings/{holding_id}/price-history", response_model=PriceHistoryResponse)
async def get_price_history(
    holding_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Daily closes since the written case was recorded (capped 30–90 days),
    plus the monitoring events in that window — the chart is the life of the
    decision, not a market ticker."""
    from datetime import timedelta

    from app.models.monitoring_event import MonitoringEvent
    from app.services.market_data import fetch_daily_closes

    holding_result = await db.execute(
        select(Holding).where(Holding.id == holding_id, Holding.user_id == current_user.id)
    )
    holding = holding_result.scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    thesis_result = await db.execute(
        select(Thesis)
        .where(
            Thesis.holding_id == holding_id,
            Thesis.status.in_(["active", "needs_review", "draft"]),
        )
        .order_by(Thesis.created_at.desc())
        .limit(1)
    )
    thesis = thesis_result.scalar_one_or_none()

    now = datetime.now(timezone.utc)
    min_start = now - timedelta(days=30)
    max_start = now - timedelta(days=90)
    thesis_created = None
    if thesis is not None:
        thesis_created = thesis.created_at
        if thesis_created.tzinfo is None:
            thesis_created = thesis_created.replace(tzinfo=timezone.utc)
    thesis_anchored = thesis_created is not None and thesis_created < min_start
    start = min(max(thesis_created, max_start), min_start) if thesis_created else min_start

    closes = await fetch_daily_closes(holding.ticker, start, expected_currency=holding.currency)

    events_result = await db.execute(
        select(MonitoringEvent)
        .where(
            MonitoringEvent.holding_id == holding_id,
            MonitoringEvent.created_at >= start,
        )
        .order_by(MonitoringEvent.created_at.asc())
    )
    events = [
        PriceHistoryEvent(
            date=event.created_at.date().isoformat(),
            title=event.title,
            verdict=event.verdict,
            severity=event.severity,
        )
        for event in events_result.scalars().all()
    ]

    return PriceHistoryResponse(
        ticker=holding.ticker,
        currency=holding.currency or "GBP",
        thesis_anchored=thesis_anchored,
        start_date=start.date().isoformat(),
        points=[PricePoint(date=date, close=close) for date, close in closes],
        events=events,
        average_cost=float(holding.average_cost_native) if holding.average_cost_native is not None else None,
    )


@router.get("/holdings/{holding_id}/conviction-log", response_model=ConvictionLogResponse)
async def get_conviction_log(
    holding_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from datetime import timedelta
    from sqlalchemy import and_
    from app.models.claim_review import ClaimReview
    from app.models.conviction_log_entry import ConvictionLogEntry
    from app.models.decision_snapshot import DecisionSnapshot
    from app.models.monitoring_event import MonitoringEvent
    from app.services.conviction_log import (
        EVIDENCE_RECEIVED,
        EVIDENCE_REVIEWED,
        POST_EARNINGS_REVIEW,
        QUARTERLY_REVIEW,
        REASON_INVALIDATED,
    )
    from app.services.decision_resolution import SOFT_READ_DAYS
    from app.services.monitoring_review import IGNORE_ACTIONS

    # Verify holding belongs to user
    holding_result = await db.execute(
        select(Holding).where(Holding.id == holding_id, Holding.user_id == current_user.id)
    )
    holding = holding_result.scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    # Fetch all entries, newest first
    entries_result = await db.execute(
        select(ConvictionLogEntry)
        .where(ConvictionLogEntry.holding_id == holding_id, ConvictionLogEntry.user_id == current_user.id)
        .order_by(ConvictionLogEntry.created_at.desc())
    )
    entries = entries_result.scalars().all()

    # Older evidence entries have no event_id and simply never merge.
    parsed_event_ids: dict[str, uuid.UUID] = {}
    for e in entries:
        if e.entry_type in (EVIDENCE_RECEIVED, EVIDENCE_REVIEWED) and e.metadata_json:
            eid = e.metadata_json.get("event_id")
            if eid and eid not in parsed_event_ids:
                try:
                    parsed_event_ids[eid] = uuid.UUID(eid)
                except ValueError:
                    pass

    # Load monitoring events in bulk
    events_by_id: dict[uuid.UUID, MonitoringEvent] = {}
    if parsed_event_ids:
        events_result = await db.execute(
            select(MonitoringEvent).where(
                MonitoringEvent.holding_id == holding_id, MonitoringEvent.id.in_(parsed_event_ids.values())
            )
        )
        events_by_id = {ev.id: ev for ev in events_result.scalars().all()}

    # Older check-ins only stored a session_id in the log. A session's answers
    # share the decision timestamp, not the log's database-generated timestamp.
    snapshots_by_event: dict[uuid.UUID, DecisionSnapshot] = {}
    snapshots_by_session: dict[str, DecisionSnapshot] = {}
    snapshots_by_id: dict[str, DecisionSnapshot] = {}
    if any(e.entry_type in (EVIDENCE_REVIEWED, REASON_INVALIDATED) for e in entries):
        rows = await db.execute(
            select(DecisionSnapshot, ClaimReview.session_id)
            .outerjoin(ClaimReview, and_(
                DecisionSnapshot.decision_source == "thesis_check_in",
                DecisionSnapshot.thesis_id == ClaimReview.thesis_id,
                DecisionSnapshot.decided_at == ClaimReview.created_at,
            ))
            .where(
                DecisionSnapshot.holding_id == holding_id, DecisionSnapshot.user_id == current_user.id,
                DecisionSnapshot.decision_source.in_(["event_review", "thesis_check_in"]),
            )
            .order_by(DecisionSnapshot.decided_at.asc())
        )
        for snap, session_id in rows:
            snapshots_by_id[str(snap.id)] = snap
            if session_id:
                snapshots_by_session[str(session_id)] = snap
            if snap.monitoring_event_id:
                snapshots_by_event[snap.monitoring_event_id] = snap

    # Compute reason age: days since first reason_created entry (fall back to earliest thesis)
    reason_age_days = None
    for entry in reversed(entries):
        if entry.entry_type == "reason_created":
            reason_age_days = _age_in_days(entry.created_at)
            break
    if reason_age_days is None:
        earliest_thesis_result = await db.execute(
            select(Thesis.created_at)
            .where(Thesis.holding_id == holding_id)
            .order_by(Thesis.created_at.asc())
            .limit(1)
        )
        earliest_thesis_date = earliest_thesis_result.scalar_one_or_none()
        if earliest_thesis_date is not None:
            reason_age_days = _age_in_days(earliest_thesis_date)

    review_types = {EVIDENCE_REVIEWED, POST_EARNINGS_REVIEW, QUARTERLY_REVIEW, REASON_INVALIDATED}
    review_count = sum(
        1 for e in entries if e.entry_type in review_types
        and (e.metadata_json or {}).get("action") not in IGNORE_ACTIONS
    )

    # One evidence item = one card. When an event has both a received entry and
    # a reviewed entry, fold the arrival into the (newest) reviewed entry —
    # evidence description + decision + outcome — and drop the standalone
    # received row. The log table itself stays append-only.
    def _entry_event_uuid(e: ConvictionLogEntry) -> uuid.UUID | None:
        eid = e.metadata_json.get("event_id") if e.metadata_json else None
        return parsed_event_ids.get(eid) if eid else None

    received_by_event: dict[uuid.UUID, ConvictionLogEntry] = {}
    for e in reversed(entries):  # oldest first, so the original arrival wins
        if e.entry_type == EVIDENCE_RECEIVED:
            ev_id = _entry_event_uuid(e)
            if ev_id and ev_id not in received_by_event:
                received_by_event[ev_id] = e

    merge_source: dict[uuid.UUID, ConvictionLogEntry] = {}  # reviewed entry id -> received entry
    merged_received_ids: set[uuid.UUID] = set()
    events_merged: set[uuid.UUID] = set()
    for e in entries:  # newest first: the latest review absorbs the arrival
        if e.entry_type != EVIDENCE_REVIEWED:
            continue
        ev_id = _entry_event_uuid(e)
        if ev_id and ev_id in received_by_event and ev_id not in events_merged:
            received = received_by_event[ev_id]
            merge_source[e.id] = received
            merged_received_ids.add(received.id)
            events_merged.add(ev_id)

    # Build enriched entry responses
    enriched: list[ConvictionLogEntryResponse] = []
    for e in entries:
        if e.id in merged_received_ids:
            continue
        extra: dict = {}
        ev_id = (
            _entry_event_uuid(e)
            if e.entry_type in (EVIDENCE_RECEIVED, EVIDENCE_REVIEWED)
            else None
        )
        event = events_by_id.get(ev_id) if ev_id else None
        if event:
            extra["event_title"] = event.title
            extra["event_severity"] = event.severity
        if e.entry_type in (EVIDENCE_REVIEWED, REASON_INVALIDATED):
            metadata = e.metadata_json or {}
            snap = (snapshots_by_id.get(metadata.get("snapshot_id"))
                    or snapshots_by_session.get(metadata.get("session_id"))
                    or snapshots_by_event.get(ev_id))
            if snap and snap.thesis_id == e.thesis_id:
                saved = snap.condition_snapshot or {}
                extra["bucket"] = snap.bucket
                extra["bet_text"] = snap.bet_text
                extra["what_would_change_my_mind"] = saved.get("break_condition")
                extra["metadata_json"] = {**metadata, "notes": saved.get("verdict_note") or metadata.get("notes")}
                if snap.resolved_at:
                    extra["resolution_read"] = (snap.resolution_json or {}).get("read") or "No comparable figures were available."
                else:
                    extra["follow_up_at"] = snap.next_test_at or snap.decided_at + timedelta(days=SOFT_READ_DAYS)
            received = merge_source.get(e.id)
            if received is not None:
                # the evidence description reads better than "action: summary"
                extra["content"] = received.content
                extra["received_at"] = received.created_at
        base = ConvictionLogEntryResponse.model_validate(e, from_attributes=True)
        enriched.append(base.model_copy(update=extra) if extra else base)

    return ConvictionLogResponse(
        entries=enriched,
        reason_age_days=reason_age_days,
        review_count=review_count,
    )


@router.post(
    "/holdings/{holding_id}/conviction-log",
    response_model=ConvictionLogEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_manual_note(
    holding_id: uuid.UUID,
    body: ManualNoteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.conviction_log import MANUAL_NOTE, append_log_entry

    # Verify holding belongs to user
    holding_result = await db.execute(
        select(Holding).where(Holding.id == holding_id, Holding.user_id == current_user.id)
    )
    holding = holding_result.scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    # Need a thesis for this holding
    thesis_result = await db.execute(
        select(Thesis).where(
            Thesis.holding_id == holding_id,
            Thesis.user_id == current_user.id,
            Thesis.status.in_(["draft", "active", "needs_review"]),
        ).order_by(Thesis.created_at.desc()).limit(1)
    )
    thesis = thesis_result.scalar_one_or_none()
    if thesis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active thesis for this holding")

    entry = append_log_entry(
        db,
        thesis_id=thesis.id,
        holding_id=holding.id,
        user_id=current_user.id,
        entry_type=MANUAL_NOTE,
        content=body.content,
        metadata=await research_metadata(holding.ticker, body.research) if body.research else None,
    )
    await db.commit()
    await db.refresh(entry)
    return entry

from datetime import date, datetime, timezone
import logging
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from app.schemas.research import CompanyProfile, CompanyResearchResponse, ResearchValuationResponse
from app.services.company_research import build_company_research
from app.services.edgar import get_company_facts, get_company_profile
from app.services.research_valuation import attach_market_quote, build_valuation_inputs, fetch_research_quote
from app.config import settings
from app.limiter import limiter
from app.schemas.thesis import StressTestRequest, StressTestResponse
from app.services.stress_test import run_stress_test
from app.services.market_data import fetch_company_data, detect_native_currency

router = APIRouter(prefix="/api/research", tags=["research"])
logger = logging.getLogger(__name__)


@router.get("/companies/{ticker}", response_model=CompanyResearchResponse)
@limiter.limit("20/minute")
async def company_research(request: Request, ticker: str, as_of: date | None = None, period: Literal["annual", "quarterly", "ttm"] = "annual"):
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    today = datetime.now(timezone.utc).date()
    cutoff = as_of or today
    if cutoff > today:
        raise HTTPException(400, "Choose today's date or an earlier date.")
    try:
        company = await get_company_facts(symbol)
    except Exception:
        logger.exception("Company financial research unavailable for %s", symbol)
        raise HTTPException(503, "Financial filings are temporarily unavailable. Please try again.") from None
    if company is None:
        return CompanyResearchResponse(ticker=symbol, company_name=symbol, as_of=cutoff, status="unsupported", period=period)
    cik, data = company
    return build_company_research(symbol, cik, data, cutoff, period)


@router.get("/companies/{ticker}/profile", response_model=CompanyProfile | None)
@limiter.limit("20/minute")
async def company_profile(request: Request, ticker: str):
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    try:
        return await get_company_profile(symbol)
    except Exception:
        logger.exception("Company profile unavailable for %s", symbol)
        raise HTTPException(503, "Company profile temporarily unavailable.") from None


@router.get("/companies/{ticker}/valuation", response_model=ResearchValuationResponse)
@limiter.limit("15/minute")
async def company_valuation(request: Request, ticker: str, as_of: date | None = None):
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    today = datetime.now(timezone.utc).date()
    cutoff = as_of or today
    if cutoff > today:
        raise HTTPException(400, "Choose today's date or an earlier date.")
    try:
        company = await get_company_facts(symbol)
        if not company:
            return ResearchValuationResponse(ticker=symbol, company_name=symbol, as_of=cutoff, status="unsupported")
        cik, data = company
        # Current ticker metadata cannot verify a historical security's share
        # class. Restrict auto share-based calculations to current single-symbol
        # issuers. Historical comparisons can still use a user-entered market cap.
        profile = None
        if cutoff == today and settings.research_quotes_enabled and settings.alpha_vantage_api_key:
            try:
                profile = await get_company_profile(symbol)
            except Exception:
                logger.warning("Could not verify listing for %s", symbol)
        single_class = bool(
            profile
            and profile.get("listed_symbols") == [symbol.removesuffix("_US_EQ").replace(".", "-")]
            and profile.get("exchange") in {"Nasdaq", "NYSE", "NYSE American"}
        )
        inputs = build_valuation_inputs(symbol, cik, data, cutoff, single_class=single_class)
        inputs["quote_mode"] = "manual"
        if single_class and inputs["shares_date"] and inputs["status"] == "available":
            quote = await fetch_research_quote(symbol, cutoff, inputs["shares_date"])
            attach_market_quote(inputs, quote)
            if inputs["multiples"]:
                inputs["quote_mode"] = "provider"
        return inputs
    except Exception:
        logger.exception("Company valuation unavailable for %s", symbol)
        raise HTTPException(503, "Valuation inputs are temporarily unavailable.") from None


@router.post("/stress-test", response_model=StressTestResponse)
@limiter.limit("2/hour")
async def stress_test(request: Request, body: StressTestRequest):
    ticker = body.ticker.upper().strip()

    company_data = await fetch_company_data(ticker)

    result = await run_stress_test(
        ticker=ticker,
        draft_thesis=body.draft_thesis,
        company_data=company_data,
    )

    # Prefer the provider's authoritative currency; fall back to the suffix
    # heuristic only when the provider didn't report one (e.g. fetch failed).
    currency = (company_data.currency if company_data else None) or detect_native_currency(ticker)

    return StressTestResponse(
        ticker=result.ticker,
        bear_case=result.bear_case,
        key_risks=result.key_risks,
        risk_groups=result.risk_groups,
        blind_spots=result.blind_spots,
        what_to_watch=result.what_to_watch,
        current_price=result.current_price,
        currency=currency,
        cached=result.cached,
        source_notes=result.source_notes,
        candidate_signals=result.candidate_signals,
    )

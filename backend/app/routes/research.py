from datetime import date, datetime, timezone
import logging
import re
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.dependencies import private_research_user
from app.models.research_follow import ResearchFollow, figures_cik
from app.models.user import User
from app.services.activation import (
    BrowserStage, after_save, decision_consent, measurement_allowed, record, return_consent, visitor_from,
)
from app.schemas.research import FollowRequest, FollowResponse, FollowReview, NextCheckRequest, ResearchTiming
from app.schemas.research import CompanySearchRequest, CompanySearchResponse
from app.services.research_follows import create_follow
from app.services.following_email import changes, check_unavailable
from app.schemas.research import CompanyProfile, CompanyResearchResponse, ResearchValuationResponse
from app.schemas.research_idea import ResearchIdea, ResearchIdeaQuestion
from app.services.company_research import build_company_research
from app.services.company_search import search_companies
from app.services.listing_search import ListingSearchUnavailable
from app.services.edgar import get_company_facts, get_company_profile
from app.services.idea_research import UnsupportedIdea, explore_idea
from app.services.research_receipt import with_receipt
from app.services.research_valuation import (
    attach_market_quote, build_valuation_inputs, completed_us_session, fetch_research_quote, replay_return, single_us_listing,
)
from app.services.time_machine import archive_for, stage
from app.config import settings
from app.limiter import limiter
from app.schemas.thesis import StressTestRequest, StressTestResponse
from app.services.stress_test import run_stress_test
from app.services.market_data import company_description, fetch_company_data, detect_native_currency

router = APIRouter(prefix="/api/research", tags=["research"])
logger = logging.getLogger(__name__)


class BrowserMilestone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: BrowserStage


@router.post("/search", response_model=CompanySearchResponse)
@limiter.limit("60/minute")
async def company_search(request: Request, body: CompanySearchRequest):
    try:
        return await search_companies(body.query, directory_only=body.directory_only)
    except ListingSearchUnavailable:
        raise HTTPException(503, "Company search is temporarily unavailable. Try again.") from None


@router.post("/ideas/explore", response_model=ResearchIdea, response_model_exclude_none=True)
@limiter.limit("6/minute;20/hour")
async def research_idea(request: Request, body: ResearchIdeaQuestion):
    try:
        return with_receipt(await explore_idea(body.question))
    except UnsupportedIdea as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        # SDK and validation errors can include the question or generated text.
        logger.warning("Idea research unavailable (%s)", type(exc).__name__)
        raise HTTPException(
            503, "We couldn’t research that question right now. Try an example or come back later.",
        ) from None


@router.post("/activation", status_code=204)
@limiter.limit("20/minute")
async def activation(request: Request, body: BrowserMilestone, db: AsyncSession = Depends(get_db)):
    if visitor := visitor_from(request):
        await record(db, visitor, body.stage, datetime.now(timezone.utc),
                     decisions=decision_consent(request), returns=return_consent(request))


@router.post("/timing", status_code=204)
@limiter.limit("20/minute")
async def research_timing(request: Request, body: ResearchTiming):
    # Older builds posted timings even with measurement disabled. Require an
    # explicit opt-in signal without attaching the browser ID to these logs.
    if not measurement_allowed(request) or request.headers.get("X-Penkeep-Usage") != "allow":
        return
    logging.getLogger("uvicorn.error").info("research_timing stage=%s elapsed_ms=%d", body.stage, body.elapsed_ms)


@router.get("/following", response_model=list[FollowResponse])
async def following(user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db)):
    return list(await db.scalars(select(ResearchFollow).where(
        ResearchFollow.user_id == user.id
    ).order_by(ResearchFollow.created_at.desc())))


def _existing_follow(row: ResearchFollow, body: FollowRequest) -> ResearchFollow:
    # A duplicate can lose a race with another request. A supplied snapshot
    # may disqualify a match, but never sets or changes the stored issuer.
    if body.research:
        requested = figures_cik([q.model_dump(include={"sources"}) for q in body.research.questions])
        if not requested or requested != row.issuer_cik:
            raise HTTPException(409, "This ticker is already followed for a different company. Check your original filings.")
    return row


@router.post("/following", response_model=FollowResponse)
@limiter.limit("20/minute")
async def follow(request: Request, body: FollowRequest, background_tasks: BackgroundTasks, user: User = Depends(private_research_user),
                 db: AsyncSession = Depends(get_db)):
    key = (user.id, body.ticker)
    existing = await db.get(ResearchFollow, key)
    if existing:
        return _existing_follow(existing, body)
    row = await create_follow(user.id, body)
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.get(ResearchFollow, key)
        if existing:
            return _existing_follow(existing, body)
        raise
    after_save(request, background_tasks, db, "followed")
    await db.refresh(row)
    return row


@router.put("/following/{ticker}", response_model=FollowResponse)
@limiter.limit("20/minute")
async def change_questions(request: Request, ticker: str, body: FollowRequest,
                           user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db)):
    if not body.research or body.ticker != ticker:
        raise HTTPException(422, "Choose questions for this company.")
    replacement = await create_follow(user.id, body)
    row = await db.get(ResearchFollow, (user.id, ticker), with_for_update=True)
    if row is None:
        raise HTTPException(404, "Company not followed.")
    if row.issuer_cik != replacement.issuer_cik:
        raise HTTPException(409, "These filings belong to a different company. Check the ticker before following it again.")
    row.company_name = replacement.company_name
    row.questions = replacement.questions
    row.latest = replacement.latest
    row.notified = replacement.latest
    row.reviewed = replacement.reviewed
    row.checked_at = replacement.checked_at
    row.failed_at = replacement.failed_at
    await db.commit()
    return row


@router.put("/following/{ticker}/next-check", response_model=FollowResponse)
async def set_next_check(
    ticker: str, body: NextCheckRequest,
    user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db),
):
    row = await db.get(ResearchFollow, (user.id, ticker), with_for_update=True)
    if row is None:
        raise HTTPException(404, "Company not followed.")
    row.next_check = body.next_check
    await db.commit()
    return row


@router.post("/following/{ticker}/review", response_model=FollowResponse)
async def review_follow(
    request: Request, ticker: str, body: FollowReview, background_tasks: BackgroundTasks,
    user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db),
):
    row = await db.get(ResearchFollow, (user.id, ticker), with_for_update=True)
    if row is None:
        raise HTTPException(404, "Company not followed.")
    if row.checked_at != body.checked_at:
        raise HTTPException(409, "A new check finished. Refresh to review the latest figures.")
    if row.verified_latest != row.latest:
        raise HTTPException(409, "We couldn’t verify that these figures belong to the company you followed.")
    had_update = not check_unavailable(row, datetime.now(timezone.utc)) and bool(changes(row))
    row.reviewed = [new or old for new, old in zip(row.latest, row.reviewed, strict=True)]
    row.mark_notified()
    await db.commit()
    if had_update:
        after_save(request, background_tasks, db, "update_reviewed")
    return row


@router.delete("/following/{ticker}", status_code=204)
async def unfollow(ticker: str, user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(ResearchFollow, (user.id, ticker))
    if row:
        await db.delete(row)
        await db.commit()


@router.get("/companies/{ticker}", response_model=CompanyResearchResponse)
@limiter.limit("20/minute")
async def company_research(
    request: Request, ticker: str, as_of: date | None = None,
    period: Literal["annual", "quarterly", "ttm"] = "annual", fallback: Literal["annual"] | None = None,
):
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
    return build_company_research(
        symbol, cik, data, cutoff, period, fallback_to_annual=fallback == "annual" and as_of is None,
    )


@router.get("/companies/{ticker}/profile", response_model=CompanyProfile | None)
@limiter.limit("20/minute")
async def company_profile(request: Request, ticker: str):
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    try:
        profile = await get_company_profile(symbol)
        if not profile:
            return None
        return {**profile, "description": await company_description(symbol)}
    except Exception:
        logger.exception("Company profile unavailable for %s", symbol)
        raise HTTPException(503, "Company profile temporarily unavailable.") from None


@router.get("/companies/{ticker}/replay")
@limiter.limit("30/minute")
async def company_replay(request: Request, ticker: str, step: Literal["opening", "next", "final", "return"] = "opening",
                         start: date | None = None):
    symbol = ticker.strip().upper().removesuffix("_US_EQ")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    if step != "opening" and not start:
        raise HTTPException(400, "Choose a starting report.")
    if step == "return" and not (settings.research_quotes_enabled and settings.alpha_vantage_api_key):
        return None
    try:
        archive = await archive_for(symbol, datetime.now(timezone.utc).date())
    except Exception:
        logger.exception("Time Machine unavailable for %s", symbol)
        raise HTTPException(503, "We couldn’t load the filings. Please try again.") from None
    if not archive or not archive[2]:
        raise HTTPException(404, f"No replay for {symbol} yet. We need four comparable US annual reports with sales, profit and cash flow.")
    cik, name, windows = archive
    replay = windows.get(start or max(windows))
    if replay is None:
        raise HTTPException(404, "That starting report is unavailable. Choose another year.")
    if step == "return":
        try:
            if single_us_listing(await get_company_profile(symbol), symbol, cik):
                return await replay_return(symbol, replay.opening.revenue.filed, replay.final.revenue.filed)
        except Exception:
            logger.warning("Time Machine price history unavailable for %s", symbol)
        return None
    result = stage(symbol, cik, name, replay, step)
    if step == "opening":
        result["starts"] = sorted(windows, reverse=True)
    return result


@router.get("/companies/{ticker}/valuation", response_model=ResearchValuationResponse)
@limiter.limit("15/minute")
async def company_valuation(request: Request, ticker: str, as_of: date | None = None):
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", symbol):
        raise HTTPException(400, "Invalid ticker")
    now = datetime.now(timezone.utc)
    today = now.date()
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
        single_class = single_us_listing(profile, symbol, cik)
        inputs = build_valuation_inputs(symbol, cik, data, cutoff, single_class=single_class)
        inputs["quote_mode"] = "manual"
        if single_class and inputs["shares_date"] and inputs["status"] == "available":
            quote = await fetch_research_quote(symbol, completed_us_session(now), inputs["shares_date"])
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
        current_price=result.current_price if currency else None,
        currency=currency,
        cached=result.cached,
        source_notes=result.source_notes,
        candidate_signals=result.candidate_signals,
    )

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.dependencies import get_current_user
from app.services.activation import after_save, decision_milestone
from app.models.earnings_calendar import EarningsCalendar
from app.models.holding import Holding
from app.models.onboarding_draft import OnboardingDraft
from app.models.onboarding_state import OnboardingState
from app.models.thesis import Thesis
from app.models.user import User
from app.schemas.onboarding import (
    CandidateSignalSchema,
    ConfirmSignalsRequest,
    ConfirmSignalsResponse,
    GroundingRequest,
    GroundingResponse,
    HoldingContextResponse,
    OnboardingStateResponse,
    OnboardingStatusResponse,
    OnboardingStepStatus,
    SetInvestorProfileRequest,
    SynthesisRequest,
    SynthesisResponse,
)
from app.services.ai_thesis import assess_thesis_vagueness, synthesize_thesis_from_qa
from app.services.conviction_log import REASON_CREATED, append_log_entry
from app.services.case_research import research_metadata
from app.services.decomposition import apply_candidate_signals_to_thesis
from app.services.stress_test import CandidateSignal
from app.services.thesis_grounding import build_grounding_payload
from app.services.onboarding import (
    get_or_create_state, lock_for_reason_creation, mark_onboarding_completed, set_investor_profile,
)

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

CURRENT_THESIS_STATUSES = ["draft", "active", "needs_review"]


@router.get("/status", response_model=OnboardingStatusResponse)
async def onboarding_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state = await get_or_create_state(db, current_user.id)
    if current_user.onboarding_completed_at is not None or state.onboarding_completed_at is not None:
        holdings_count_result = await db.execute(
            select(func.count()).select_from(Holding).where(Holding.user_id == current_user.id)
        )
        holdings_count = holdings_count_result.scalar() or 0

        theses_count_result = await db.execute(
            select(func.count()).select_from(Thesis).where(
                Thesis.user_id == current_user.id,
                Thesis.status.in_(CURRENT_THESIS_STATUSES),
            )
        )
        theses_count = theses_count_result.scalar() or 0

        return OnboardingStatusResponse(
            completed=True,
            current_step=None,
            steps={
                "import_holdings": OnboardingStepStatus(done=True, count=holdings_count),
                "write_first_thesis": OnboardingStepStatus(done=True, count=theses_count),
                "review_portfolio_health": OnboardingStepStatus(done=True),
            },
        )

    # Compute from live data
    holdings_count_result = await db.execute(
        select(func.count()).select_from(Holding).where(Holding.user_id == current_user.id)
    )
    holdings_count = holdings_count_result.scalar() or 0
    has_holdings = holdings_count > 0

    theses_count_result = await db.execute(
        select(func.count()).select_from(Thesis).where(
            Thesis.user_id == current_user.id,
            Thesis.status.in_(CURRENT_THESIS_STATUSES),
        )
    )
    theses_count = theses_count_result.scalar() or 0
    has_thesis = theses_count > 0

    all_done = has_holdings and has_thesis
    if all_done:
        completed_at = datetime.now(timezone.utc)
        await mark_onboarding_completed(db, user_id=current_user.id, completed_at=completed_at)
        await db.commit()

    if not has_holdings:
        current_step = "import_holdings"
    elif not has_thesis:
        current_step = "write_first_thesis"
    else:
        current_step = None

    return OnboardingStatusResponse(
        completed=all_done,
        current_step=current_step,
        steps={
            "import_holdings": OnboardingStepStatus(done=has_holdings, count=holdings_count),
            "write_first_thesis": OnboardingStepStatus(done=has_thesis, count=theses_count),
            "review_portfolio_health": OnboardingStepStatus(done=all_done),
        },
    )


class SuggestedHolding(BaseModel):
    id: str
    ticker: str
    name: str


class OnboardingBannerResponse(BaseModel):
    show: bool
    banner_type: str | None
    message: str | None
    holdings_count: int
    reasons_count: int
    suggested_holding: SuggestedHolding | None = None


class DraftReviewRequest(BaseModel):
    action: str  # keep | dismiss


@router.get("/banner", response_model=OnboardingBannerResponse)
async def onboarding_banner(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # If user completed onboarding (old flow), no banner
    if current_user.onboarding_completed_at is not None:
        return OnboardingBannerResponse(show=False, banner_type=None, message=None, holdings_count=0, reasons_count=0)

    state = await get_or_create_state(db, current_user.id)

    # If drip onboarding completed, no banner
    if state.onboarding_completed_at is not None:
        return OnboardingBannerResponse(show=False, banner_type=None, message=None, holdings_count=0, reasons_count=0)

    holdings_result = await db.execute(
        select(Holding).where(Holding.user_id == current_user.id)
    )
    holdings = holdings_result.scalars().all()
    holdings_count = len(holdings)

    if holdings_count == 0:
        return OnboardingBannerResponse(show=False, banner_type=None, message=None, holdings_count=0, reasons_count=0)

    theses_result = await db.execute(
        select(Thesis).where(
            Thesis.user_id == current_user.id,
            Thesis.status.in_(CURRENT_THESIS_STATUSES),
        )
    )
    theses = theses_result.scalars().all()
    reasons_count = len(theses)
    thesis_holding_ids = {str(t.holding_id) for t in theses}

    now = datetime.now(timezone.utc)
    uncovered = [h for h in holdings if str(h.id) not in thesis_holding_ids]

    # Day 0: no reason written yet
    if state.first_reason_written_at is None:
        noun = "holding" if holdings_count == 1 else "holdings"
        message = f"You have {holdings_count} {noun}. Let's start with one — which matters most to you?"
        top = max(holdings, key=lambda h: float(h.current_value or 0), default=None)
        return OnboardingBannerResponse(
            show=True,
            banner_type="start_first_reason",
            message=message,
            holdings_count=holdings_count,
            reasons_count=reasons_count,
            suggested_holding=SuggestedHolding(id=str(top.id), ticker=top.ticker, name=top.name) if top else None,
        )

    # First 24h after the first reason: confirm monitoring has started before nudging for more.
    # (test_banner_add_more_reasons / test_banner_hidden_above_50pct push first_reason_written_at
    # back >24h precisely to skip this window.)
    first_reason_written_at = state.first_reason_written_at
    if first_reason_written_at.tzinfo is None:
        first_reason_written_at = first_reason_written_at.replace(tzinfo=timezone.utc)
    if now - first_reason_written_at < timedelta(hours=24):
        message = (
            "Nice — your first reason is in. We're now monitoring it against the market, "
            "news, and filings. We'll flag anything that challenges it."
        )
        return OnboardingBannerResponse(
            show=True,
            banner_type="first_reason_monitoring",
            message=message,
            holdings_count=holdings_count,
            reasons_count=reasons_count,
        )

    # >50% covered — stop drip banner
    if reasons_count / holdings_count > 0.5:
        return OnboardingBannerResponse(show=False, banner_type=None, message=None, holdings_count=holdings_count, reasons_count=reasons_count)

    # Day 3+: suggest next holding
    if not uncovered:
        return OnboardingBannerResponse(show=False, banner_type=None, message=None, holdings_count=holdings_count, reasons_count=reasons_count)

    # Find best suggestion: earnings soonest, then highest value
    suggested: Holding | None = None
    earliest_earnings: datetime | None = None
    upcoming_window = now + timedelta(days=30)

    tickers = [h.ticker for h in uncovered]
    earnings_result = await db.execute(
        select(EarningsCalendar).where(
            EarningsCalendar.ticker.in_(tickers),
            EarningsCalendar.report_date >= now,
            EarningsCalendar.report_date <= upcoming_window,
        ).order_by(EarningsCalendar.report_date).limit(1)
    )
    next_earnings = earnings_result.scalar_one_or_none()
    if next_earnings is not None:
        suggested = next((h for h in uncovered if h.ticker == next_earnings.ticker), None)

    if suggested is None:
        # Fall back to highest value holding without a reason
        suggested = max(uncovered, key=lambda h: float(h.current_value or 0), default=uncovered[0])

    message = (
        f"You've written a reason for {reasons_count} of {holdings_count} holdings. "
        f"{holdings_count - reasons_count} still have no written reason — add one for {suggested.ticker}?"
    )
    return OnboardingBannerResponse(
        show=True,
        banner_type="add_more_reasons",
        message=message,
        holdings_count=holdings_count,
        reasons_count=reasons_count,
        suggested_holding=SuggestedHolding(
            id=str(suggested.id),
            ticker=suggested.ticker,
            name=suggested.name,
        ),
    )


# ---------------------------------------------------------------------------
# Wizard activation endpoints
# ---------------------------------------------------------------------------


@router.get("/state", response_model=OnboardingStateResponse)
async def wizard_state(
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state = await get_or_create_state(db, current_user.id)
    if db.new:
        await db.commit()
    if state.investor_profile:
        decision_milestone(request, background_tasks, db, "profile", profile=state.investor_profile)
    return OnboardingStateResponse(
        portfolio_connected=state.portfolio_connected_at is not None,
        drafts_generated_at=state.drafts_generated_at,
        drafts_reviewed_at=state.drafts_reviewed_at,
        wizard_skipped_at=state.wizard_skipped_at,
        wizard_completed_at=state.wizard_completed_at,
        reasons_written_count=state.reasons_written_count or 0,
        investor_profile=state.investor_profile,
    )


@router.post("/profile", response_model=OnboardingStateResponse)
async def wizard_profile(
    request: Request,
    background_tasks: BackgroundTasks,
    body: SetInvestorProfileRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.investor_profile not in {"thesis_driven", "hearsay_driven"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid investor profile")
    state = await set_investor_profile(db, current_user.id, body.investor_profile)
    await db.commit()
    decision_milestone(request, background_tasks, db, "profile", profile=state.investor_profile)
    return OnboardingStateResponse(
        portfolio_connected=state.portfolio_connected_at is not None,
        drafts_generated_at=state.drafts_generated_at,
        drafts_reviewed_at=state.drafts_reviewed_at,
        wizard_skipped_at=state.wizard_skipped_at,
        wizard_completed_at=state.wizard_completed_at,
        reasons_written_count=state.reasons_written_count or 0,
        investor_profile=state.investor_profile,
    )


@router.post("/skip", status_code=status.HTTP_204_NO_CONTENT)
async def wizard_skip(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state = await get_or_create_state(db, current_user.id)
    if state.wizard_skipped_at is None:
        state.wizard_skipped_at = datetime.now(timezone.utc)
    await db.commit()


@router.post("/complete", status_code=status.HTTP_204_NO_CONTENT)
async def wizard_complete(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    state = await get_or_create_state(db, current_user.id)
    now = datetime.now(timezone.utc)
    if state.wizard_completed_at is None:
        state.wizard_completed_at = now
    await db.commit()

    # The climb just left this user with active, decomposed theses. Run their
    # first monitoring pass now so the dashboard they land on shows real signal,
    # not an unverified "all calm". Idempotent + best-effort across all holdings.
    from app.services.check_now import run_first_pulse
    background_tasks.add_task(run_first_pulse, current_user.id)

    # Then build their first digest — the product's core value artifact — so they
    # get the curated summary in this session instead of waiting up to a week.
    # Queued after the pulse (background tasks run in order) so it captures the
    # events that pulse just produced. No-op if a digest already exists.
    from app.jobs.digest_builder import build_first_digest_for_user
    background_tasks.add_task(build_first_digest_for_user, current_user.id)


@router.post("/drafts/{draft_id}/review", status_code=status.HTTP_204_NO_CONTENT)
async def review_draft(
    request: Request,
    draft_id: uuid.UUID,
    body: DraftReviewRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.action not in {"keep", "dismiss"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid draft review action")

    result = await db.execute(
        select(OnboardingDraft).where(
            OnboardingDraft.id == draft_id,
            OnboardingDraft.user_id == current_user.id,
        )
    )
    draft = result.scalar_one_or_none()
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")

    thesis = None
    if draft.thesis_id is not None:
        thesis_result = await db.execute(
            select(Thesis).where(
                Thesis.id == draft.thesis_id,
                Thesis.user_id == current_user.id,
            )
        )
        thesis = thesis_result.scalar_one_or_none()

    now = datetime.now(timezone.utc)

    kept_holding_id = None
    activated = False
    if body.action == "keep":
        if thesis is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft thesis not found")
        activated = thesis.status == "draft" and bool(thesis.why_own_it.strip())
        thesis.status = "active"
        thesis.updated_at = now
        kept_holding_id = thesis.holding_id
    else:
        if thesis is not None:
            thesis.status = "invalidated"
            thesis.invalidated_at = now
            thesis.invalidation_reason = "Dismissed during onboarding review"
            thesis.updated_at = now

    draft.status = "reviewed"
    draft.updated_at = now

    state = await get_or_create_state(db, current_user.id)
    if state.drafts_reviewed_at is None:
        state.drafts_reviewed_at = now

    await db.commit()
    if activated:
        after_save(request, background_tasks, db, "reason_saved")

    # A kept draft just became an active thesis — give it its first pulse so the
    # user sees it actually being monitored, not a silent "intact".
    if kept_holding_id is not None:
        from app.services.check_now import run_first_pulse
        background_tasks.add_task(run_first_pulse, current_user.id, kept_holding_id)


@router.post("/synthesize", response_model=SynthesisResponse, status_code=status.HTTP_201_CREATED)
async def synthesize_thesis(
    request: Request,
    body: SynthesisRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    owner = (Holding.id == body.holding_id, Holding.user_id == current_user.id)
    holding = await db.scalar(select(Holding).where(*owner))
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    if not body.answer1.strip() or not body.answer2.strip():
        raise HTTPException(422, "Write your reason and what would change your mind.")

    async def check_available() -> None:
        statuses = CURRENT_THESIS_STATUSES if body.research or body.complete_wizard else ("active", "needs_review")
        existing = await db.scalar(select(Thesis.id).where(
            Thesis.holding_id == holding.id, Thesis.status.in_(statuses),
        ).limit(1))
        if existing:
            if not body.research:
                raise HTTPException(409, "This position already has a reason. Open it in your portfolio to edit it.")
            raise HTTPException(409, "This position already has a reason. Return to the report to add your questions.")

    await check_available()
    research = await research_metadata(holding.ticker, body.research)
    # Don't create state or hold a write lock while calling external services.
    saved_profile = await db.scalar(select(OnboardingState.investor_profile).where(
        OnboardingState.user_id == current_user.id,
    ))
    investor_profile = saved_profile or body.profile_choice or body.investor_profile

    output = await synthesize_thesis_from_qa(
        ticker=holding.ticker,
        name=holding.name,
        question1=body.question1,
        answer1=body.answer1,
        question2=body.question2,
        answer2=body.answer2,
        investor_profile=investor_profile,
    )

    # Another tab may have finished while we were synthesizing. Lock the parent
    # (there may not be any thesis row yet), then re-read in a separate query.
    ticker = await lock_for_reason_creation(db, current_user.id, holding.id)
    if ticker is None:
        raise HTTPException(404, "Holding not found")
    if ticker != holding.ticker:
        raise HTTPException(409, "This position changed. Reopen it before saving your reason.")
    await check_available()
    state = await get_or_create_state(db, current_user.id)
    if body.profile_choice and not state.investor_profile:
        state.investor_profile = body.profile_choice

    # If the AI synthesis returned an empty exit condition, fall back to the
    # user's raw answer — it's better than storing a null that silently
    # disables red-alert monitoring.
    exit_cond = (output.what_would_change_my_mind or "").strip() or (body.answer2 or "").strip() or None

    thesis = Thesis(
        holding_id=holding.id,
        user_id=current_user.id,
        status="active",
        source="wizard",
        confidence="medium",
        why_own_it=body.answer1.strip() if research else output.why_own_it,
        must_remain_true=output.must_remain_true,
        what_would_change_my_mind=body.answer2.strip() if research else exit_cond,
        ai_summary=output.ai_summary,
        interpretation=output.interpretation,
    )
    db.add(thesis)
    await db.flush()
    append_log_entry(
        db,
        thesis_id=thesis.id,
        holding_id=holding.id,
        user_id=current_user.id,
        entry_type=REASON_CREATED,
        content=thesis.why_own_it,
        metadata={"confidence": thesis.confidence, "source": thesis.source, **research},
    )

    draft_result = await db.execute(
        select(OnboardingDraft).where(
            OnboardingDraft.holding_id == holding.id,
            OnboardingDraft.user_id == current_user.id,
        )
    )
    draft = draft_result.scalar_one_or_none()
    if draft is not None:
        draft.status = "reviewed"
        draft.thesis_id = thesis.id
        draft.updated_at = datetime.now(timezone.utc)

    now = datetime.now(timezone.utc)
    state.reasons_written_count = (state.reasons_written_count or 0) + 1
    if state.first_reason_written_at is None:
        state.first_reason_written_at = now
    if state.drafts_reviewed_at is None:
        state.drafts_reviewed_at = now

    if body.complete_wizard and state.wizard_completed_at is None:
        state.wizard_completed_at = now

    await db.commit()
    if thesis.why_own_it.strip():
        after_save(request, background_tasks, db, "reason_saved")
        if body.profile_choice:
            decision_milestone(request, background_tasks, db, "profile", profile=state.investor_profile)

    # The two-question onboarding path now creates the complete three-part case.
    # Run the same truthful first check as the regular thesis creation endpoint
    # so a new position is not presented as calm before any evidence was read.
    from app.services.check_now import run_first_pulse
    background_tasks.add_task(run_first_pulse, current_user.id, holding.id)
    if body.complete_wizard:
        from app.jobs.digest_builder import build_first_digest_for_user

        background_tasks.add_task(build_first_digest_for_user, current_user.id)

    # Assess the user's RAW answers (not the AI-cleaned output) to decide whether
    # the thesis should enter the hype-buyer climb (ground via stress-test).
    assessment = assess_thesis_vagueness(
        body.answer1,
        what_would_change_my_mind=body.answer2,
        investor_profile=investor_profile,
        company=holding.name or holding.ticker,
    )

    return SynthesisResponse(
        thesis_id=thesis.id,
        why_own_it=thesis.why_own_it,
        must_remain_true=thesis.must_remain_true or "",
        what_would_change_my_mind=thesis.what_would_change_my_mind or "",
        ai_summary=thesis.ai_summary or "",
        needs_grounding=assessment.is_vague,
        # Only surface reasons when we're actually asking the user to ground the
        # thesis; the soft "no_monitorable_driver" code is internal otherwise, so
        # consumers can key off needs_grounding alone.
        grounding_reasons=assessment.reasons if assessment.is_vague else [],
        suggested_questions=assessment.suggested_questions,
    )


@router.post("/ground", response_model=GroundingResponse)
@limiter.limit("20/hour")
async def ground_thesis(
    request: Request,
    body: GroundingRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """For the hype-buyer climb: assess a draft thesis and, if it's too vague to
    monitor, return the stress-test grounding + Socratic follow-ups in one call.

    Rate-limited because it can fan out to a paid LLM stress-test (like the
    sibling /research/stress-test endpoint); the limit allows grounding a full
    portfolio during onboarding while bounding abuse."""
    result = await db.execute(
        select(Holding).where(Holding.id == body.holding_id, Holding.user_id == current_user.id)
    )
    holding = result.scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    state = await get_or_create_state(db, current_user.id)
    investor_profile = body.investor_profile or state.investor_profile

    payload = await build_grounding_payload(
        ticker=holding.ticker,
        why_own_it=body.why_own_it,
        what_would_change_my_mind=body.what_would_change_my_mind,
        investor_profile=investor_profile,
        company_name=holding.name,
    )
    return GroundingResponse(
        needs_grounding=payload.needs_grounding,
        reasons=payload.reasons,
        suggested_questions=payload.suggested_questions,
        bear_case=payload.bear_case,
        key_risks=payload.key_risks,
        what_to_watch=payload.what_to_watch,
        candidate_signals=[
            CandidateSignalSchema(
                signal_type=c.signal_type,
                label=c.label,
                threshold_pct=c.threshold_pct,
                rationale=c.rationale,
                operator=c.operator,
                watch_for=c.watch_for,
                direction=c.direction,
            )
            for c in payload.candidate_signals
        ],
    )


@router.post("/confirm-signals", response_model=ConfirmSignalsResponse)
async def confirm_signals(
    body: ConfirmSignalsRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Persist the candidate signals a user picked during the climb as active,
    monitored watches on their thesis — closing the loop from a vague reason to
    live monitoring."""
    thesis = (
        await db.execute(
            select(Thesis).where(Thesis.id == body.thesis_id, Thesis.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if thesis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thesis not found")

    holding = (
        await db.execute(
            select(Holding).where(
                Holding.id == thesis.holding_id,
                Holding.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if holding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Holding not found")

    candidates = [
        CandidateSignal(
            signal_type=s.signal_type,
            label=s.label,
            threshold_pct=s.threshold_pct,
            rationale=s.rationale,
            operator=s.operator,
            watch_for=s.watch_for,
            direction=s.direction,
        )
        for s in body.signals
    ]
    applied = await apply_candidate_signals_to_thesis(db, thesis, holding, candidates)
    await db.commit()
    return ConfirmSignalsResponse(applied=applied)


@router.get("/context/{holding_id}", response_model=HoldingContextResponse)
async def holding_context(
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

    from app.services.display_currency import get_display_currency_context

    display = await get_display_currency_context(current_user)
    return HoldingContextResponse(
        holding_id=holding.id,
        ticker=holding.ticker,
        name=holding.name,
        sector=holding.sector,
        current_price=float(holding.current_price) if holding.current_price is not None else None,
        current_value=display.convert_from_gbp(
            float(holding.current_value) if holding.current_value is not None else None
        ),
        quantity=float(holding.quantity),
        average_cost_basis=display.convert_from_gbp(float(holding.average_cost_basis)) or 0.0,
        portfolio_currency=display.portfolio_currency,
        preferred_currency=display.requested_currency,
        fx_unavailable=display.fx_unavailable,
    )

from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import private_research_user
from app.limiter import limiter
from app.models.saved_research_idea import IdeaTrack, SavedResearchIdea
from app.models.user import User
from app.schemas.research import NextCheckRequest
from app.schemas.research_idea import (
    FollowResearchIdea, IdeaSelection, ReviewResearchIdea, SavedResearchIdeaResponse, SaveResearchIdea,
)
from app.services.activation import after_save
from app.services.edgar import get_company_facts, issuer_name_key
from app.services.issuer_identity import company_cik, saved_idea_cik
from app.services.following_email import check_unavailable, idea_changed
from app.services.research_follows import latest_figures
from app.services.research_receipt import valid_receipt


router = APIRouter(prefix="/api/research/ideas", tags=["research"])


@router.get("", response_model=list[SavedResearchIdeaResponse], response_model_exclude_none=True)
async def list_ideas(user: User = Depends(private_research_user), db: AsyncSession = Depends(get_db)):
    return list(await db.scalars(
        select(SavedResearchIdea)
        .where(SavedResearchIdea.user_id == user.id)
        .order_by(SavedResearchIdea.created_at.desc(), SavedResearchIdea.id.desc())
    ))


@router.post("", response_model=SavedResearchIdeaResponse, response_model_exclude_none=True)
@limiter.limit("20/minute")
async def save_idea(
    request: Request,
    body: SaveResearchIdea,
    user: User = Depends(private_research_user),
    db: AsyncSession = Depends(get_db),
):
    # Keep the first snapshot intact, including its original wording and save date.
    if not valid_receipt(body.idea):
        raise HTTPException(422, "We couldn’t verify this answer. Ask the question again before saving it.")
    normalized = " ".join(body.idea.question.casefold().split())
    key = sha256(normalized.encode()).hexdigest()
    lookup = select(SavedResearchIdea).where(
        SavedResearchIdea.user_id == user.id, SavedResearchIdea.question_key == key
    )
    if existing := await db.scalar(lookup):
        return existing

    row = SavedResearchIdea(user_id=user.id, question_key=key, idea=body.idea.model_dump(exclude_none=True), tracks=[])
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        # A concurrent request may have saved this question first.
        await db.rollback()
        if existing := await db.scalar(lookup):
            return existing
        raise
    return row


@router.get("/{idea_id}", response_model=SavedResearchIdeaResponse, response_model_exclude_none=True)
async def get_idea(
    idea_id: UUID,
    user: User = Depends(private_research_user),
    db: AsyncSession = Depends(get_db),
):
    row = await db.scalar(select(SavedResearchIdea).where(
        SavedResearchIdea.user_id == user.id, SavedResearchIdea.id == idea_id
    ))
    if row is None:
        raise HTTPException(404, "Saved idea not found.")
    return row


async def _locked_idea(
    row: SavedResearchIdea = Depends(get_idea), db: AsyncSession = Depends(get_db),
) -> SavedResearchIdea:
    """Serialize edits, including the first follow when there are no tracks to lock."""
    owner = (SavedResearchIdea.id == row.id, SavedResearchIdea.user_id == row.user_id)
    if db.get_bind().dialect.name == "sqlite":
        # SQLite ignores SELECT FOR UPDATE. Acquire the writer lock before re-reading.
        stmt = update(SavedResearchIdea).where(*owner).values(
            question_key=SavedResearchIdea.question_key
        ).returning(SavedResearchIdea.id)
    else:
        stmt = select(SavedResearchIdea.id).where(*owner).with_for_update()
    if await db.scalar(stmt) is None:
        raise HTTPException(404, "Saved idea not found.")
    # Refresh workers lock the tracks, not the parent. Re-read their results too.
    await db.execute(select(IdeaTrack).where(IdeaTrack.idea_id == row.id).order_by(
        IdeaTrack.ticker
    ).with_for_update().execution_options(populate_existing=True))
    # The owner may have changed the note while we fetched filing data.
    await db.refresh(row, ["tracks", "next_check"])
    return row


@router.put("/{idea_id}/next-check", response_model=SavedResearchIdeaResponse, response_model_exclude_unset=True)
async def set_next_check(
    body: NextCheckRequest,
    row: SavedResearchIdea = Depends(_locked_idea),
    db: AsyncSession = Depends(get_db),
):
    row.next_check = body.next_check
    await db.commit()
    return row


def _configuration(row: SavedResearchIdea):
    return {t.ticker: (t.reviewed["key"], t.reviewed["period"], t.cik) for t in row.tracks}


async def _baseline(selection: IdeaSelection, expected_cik: str | None, name: str) -> tuple[str, dict]:
    ticker = selection.ticker
    try:
        company = await get_company_facts(ticker)
        cik = company_cik(company)
        figure = latest_figures(ticker, company, selection.period, {}).get(selection.key) if cik else None
    except Exception:
        raise HTTPException(503, f"We couldn't load filings for {ticker}. Try again shortly.") from None
    if expected_cik is None and cik:
        # Outlines saved before issuer IDs were included can only be matched by
        # their registered name. Don't infer continuity from a ticker alone.
        original = issuer_name_key(name)
        if original and original == issuer_name_key(company[1].get("entityName") or ""):
            expected_cik = cik
    if not cik or not figure or cik != expected_cik:
        raise HTTPException(422, f"We couldn't verify that figure for {ticker}. Choose another figure or company.")
    return cik, figure


@router.put("/{idea_id}/follow", response_model=SavedResearchIdeaResponse, response_model_exclude_none=True)
@limiter.limit("20/minute")
async def follow_idea(
    request: Request,
    body: FollowResearchIdea,
    background_tasks: BackgroundTasks,
    row: SavedResearchIdea = Depends(get_idea),
    db: AsyncSession = Depends(get_db),
):
    companies = {company["ticker"]: company for company in row.idea["companies"]}
    if any(item.ticker not in companies for item in body.selections):
        raise HTTPException(422, "Choose companies from this saved idea.")

    # Verify every new selection before changing anything or taking database locks.
    before = _configuration(row)
    baselines = {}
    for item in body.selections:
        existing = before.get(item.ticker)
        try:
            expected_cik = saved_idea_cik(row.idea, item.ticker, existing[2] if existing else None)
        except ValueError:
            raise HTTPException(422, "We couldn’t confirm the company in this saved answer. Ask the question again.") from None
        if existing and existing[:2] == (item.key, item.period):
            continue
        company = companies[item.ticker]
        baselines[item.ticker] = await _baseline(item, expected_cik, company["name"])

    await _locked_idea(row, db)
    if before != _configuration(row):
        raise HTTPException(409, "The companies or figures changed. Refresh and try again.")
    tracks = {track.ticker: track for track in row.tracks}
    selected = []
    for item in body.selections:
        track = tracks.get(item.ticker) or IdeaTrack(ticker=item.ticker)
        if item.ticker in baselines:
            track.cik, figure = baselines[item.ticker]
            track.reviewed = track.latest = track.notified = figure
            track.checked_at = datetime.now(timezone.utc)
            track.failed_at = None
        selected.append(track)
    row.tracks = sorted(selected, key=lambda track: track.ticker)
    await db.commit()
    if not before:
        after_save(request, background_tasks, db, "idea_followed")
    return row


@router.delete("/{idea_id}/follow", response_model=SavedResearchIdeaResponse, response_model_exclude_none=True)
async def unfollow_idea(row: SavedResearchIdea = Depends(_locked_idea), db: AsyncSession = Depends(get_db)):
    row.tracks.clear()
    await db.commit()
    return row


@router.post("/{idea_id}/review", response_model=SavedResearchIdeaResponse, response_model_exclude_none=True)
async def review_idea(
    request: Request,
    body: ReviewResearchIdea,
    background_tasks: BackgroundTasks,
    row: SavedResearchIdea = Depends(_locked_idea),
    db: AsyncSession = Depends(get_db),
):
    tracks = {track.ticker: track for track in row.verified_tracks}
    has_fresh_update = False
    for item in body.items:
        track = tracks.get(item.ticker)
        if not track or track.checked_at != item.checked_at or not idea_changed(track):
            raise HTTPException(409, "The figures changed. Refresh to review the latest figures.")
        if not check_unavailable(track, datetime.now(timezone.utc)):
            has_fresh_update = True
        track.reviewed = track.notified = track.latest
    await db.commit()
    if has_fresh_update:
        after_save(request, background_tasks, db, "update_reviewed")
    return row


@router.delete("/{idea_id}", status_code=204)
async def delete_idea(row: SavedResearchIdea = Depends(_locked_idea), db: AsyncSession = Depends(get_db)):
    await db.delete(row)
    await db.commit()

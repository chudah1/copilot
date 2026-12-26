from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_user
from app.limiter import limiter
from app.models.saved_research_idea import SavedResearchIdea
from app.models.user import User
from app.schemas.research_idea import SavedResearchIdeaResponse, SaveResearchIdea


async def _no_store(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/research/ideas", tags=["research"], dependencies=[Depends(_no_store)])


@router.get("", response_model=list[SavedResearchIdeaResponse], response_model_exclude_none=True)
async def list_ideas(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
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
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Keep the first snapshot intact, including its original wording and save date.
    normalized = " ".join(body.idea.question.casefold().split())
    key = sha256(normalized.encode()).hexdigest()
    lookup = select(SavedResearchIdea).where(
        SavedResearchIdea.user_id == user.id, SavedResearchIdea.question_key == key
    )
    if existing := await db.scalar(lookup):
        return existing

    row = SavedResearchIdea(user_id=user.id, question_key=key, idea=body.idea.model_dump(exclude_none=True))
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
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = await db.scalar(select(SavedResearchIdea).where(
        SavedResearchIdea.user_id == user.id, SavedResearchIdea.id == idea_id
    ))
    if row is None:
        raise HTTPException(404, "Saved idea not found.")
    return row


@router.delete("/{idea_id}", status_code=204)
async def delete_idea(row: SavedResearchIdea = Depends(get_idea), db: AsyncSession = Depends(get_db)):
    await db.delete(row)
    await db.commit()

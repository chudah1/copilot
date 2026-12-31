from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.research_follow import ResearchFollow
from app.models.saved_research_idea import IdeaTrack, SavedResearchIdea
from app.services.user_preferences import UserPreferences, get_user_prefs

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=UserPreferences)
async def get_settings(user: User = Depends(get_current_user)):
    return get_user_prefs(user)


@router.put("", response_model=UserPreferences)
async def update_settings(
    body: UserPreferences,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Merge into existing preferences to preserve any keys not in the schema
    await db.refresh(user, ["preferences"], with_for_update=True)
    existing = dict(user.preferences or {})
    before = get_user_prefs(user)
    # Preserve newer preferences when an older client submits only the fields it
    # knows about (for example, it must not silently reset portfolio currency).
    existing.update(body.model_dump(exclude_unset=True))
    # Freeze the previous combined subscription before company-only writes
    # can either opt new accounts in or change a legacy user's idea setting.
    existing.setdefault("idea_email", before.idea_email)
    user.preferences = existing
    after = get_user_prefs(user)
    if ((after.company_alerts_enabled and not before.company_alerts_enabled)
            or (after.company_digest_enabled and not before.company_digest_enabled)):
        # Start from what is visible now. Don't send a backlog on (re)subscription.
        rows = await db.scalars(select(ResearchFollow).where(ResearchFollow.user_id == user.id).with_for_update())
        for row in rows:
            row.mark_notified()
    if after.idea_delivery != "app" and after.idea_delivery != before.idea_delivery:
        tracks = await db.scalars(
            select(IdeaTrack)
            .join(SavedResearchIdea, SavedResearchIdea.id == IdeaTrack.idea_id)
            .where(SavedResearchIdea.user_id == user.id)
            .with_for_update(of=IdeaTrack)
        )
        for track in tracks:
            track.notified = track.latest or track.reviewed
    await db.commit()
    return get_user_prefs(user)

"""Request-scoped inputs shared by dashboard views; no cross-user cache."""
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.onboarding_draft import OnboardingDraft
from app.models.onboarding_state import OnboardingState
from app.models.user import User
from app.schemas.holding import HoldingPulseResponse, HoldingResponse, PortfolioPulseResponse
from app.services.digest_schedule import eligible_from, next_run
from app.services.display_currency import DisplayCurrencyContext, get_display_currency_context, serialize_holdings
from app.services.pulse import HoldingPulse, PortfolioCases, load_portfolio_cases, pulse_for_cases


async def load_drafts(db: AsyncSession, user_id: uuid.UUID) -> list[OnboardingDraft]:
    return list(await db.scalars(
        select(OnboardingDraft).where(OnboardingDraft.user_id == user_id)
        .order_by(OnboardingDraft.updated_at.desc(), OnboardingDraft.created_at.desc())
    ))


def latest_drafts(drafts: list[OnboardingDraft]) -> dict[uuid.UUID, OnboardingDraft]:
    latest = {}
    for draft in drafts:
        latest.setdefault(draft.holding_id, draft)
    return latest


@dataclass
class DashboardData:
    cases: PortfolioCases
    display: DisplayCurrencyContext
    holdings: list[HoldingResponse]
    drafts: list[OnboardingDraft]
    pulses: list[HoldingPulse]
    next_digest_at: datetime
    investor_profile: str | None


async def load_dashboard_data(db: AsyncSession, user: User) -> DashboardData:
    display = await get_display_currency_context(user)
    cases = await load_portfolio_cases(db, user.id)
    pulses, next_digest = await pulse_for_cases(db, cases)
    profile = await db.scalar(select(OnboardingState.investor_profile).where(OnboardingState.user_id == user.id))
    return DashboardData(cases, display, serialize_holdings(cases.holdings, display),
                         await load_drafts(db, user.id), pulses, next_digest, profile)


async def pulse_response(db: AsyncSession, user: User, pulses: list[HoldingPulse],
                         next_digest_at: datetime) -> PortfolioPulseResponse:
    earliest = await eligible_from(db, user, datetime.now(timezone.utc))
    return PortfolioPulseResponse(
        pulses=[HoldingPulseResponse.model_validate(p, from_attributes=True) for p in pulses],
        next_digest_at=(None if earliest is None else
                        next_run(earliest) if earliest > next_digest_at else next_digest_at),
    )

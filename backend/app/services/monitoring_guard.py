"""Only publish a check for the written case that was actually assessed."""
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.holding import Holding
from app.models.thesis import CURRENT_THESIS_STATUSES, Thesis


MONITORABLE_THESIS_STATUSES = CURRENT_THESIS_STATUSES


def on_current_case(timestamp):
    """SQL predicate for rows joined to their thesis, including unedited legacy cases."""
    return or_(Thesis.case_changed_at.is_(None), timestamp >= Thesis.case_changed_at)


@dataclass(frozen=True)
class ThesisSnapshot:
    id: uuid.UUID
    user_id: uuid.UUID
    holding_id: uuid.UUID
    created_at: datetime = field(compare=False)
    case_changed_at: datetime | None
    thesis_kind: str
    interpretation: dict | None
    why_own_it: str | None
    must_remain_true: str | None
    what_would_change_my_mind: str | None
    ai_summary: str | None
    calculation_rules: dict | None = None

    @classmethod
    def capture(cls, thesis: Thesis) -> "ThesisSnapshot":
        # SQLite reads timezone-aware timestamps back as naive UTC.
        changed_at = thesis.case_changed_at
        if changed_at is not None and changed_at.tzinfo is None:
            changed_at = changed_at.replace(tzinfo=timezone.utc)
        rules = getattr(thesis, "calculation_rules", None)
        return cls(
            id=thesis.id, user_id=thesis.user_id, holding_id=thesis.holding_id,
            created_at=thesis.created_at, case_changed_at=changed_at, thesis_kind=thesis.thesis_kind,
            interpretation=deepcopy(thesis.interpretation) if isinstance(thesis.interpretation, dict) else None,
            why_own_it=thesis.why_own_it, must_remain_true=thesis.must_remain_true,
            what_would_change_my_mind=thesis.what_would_change_my_mind, ai_summary=thesis.ai_summary,
            calculation_rules=deepcopy(rules) if isinstance(rules, dict) else None,
        )

    def current_conditions(self, statuses=MONITORABLE_THESIS_STATUSES):
        return (
            Thesis.id == self.id, Thesis.user_id == self.user_id, Thesis.holding_id == self.holding_id,
            Thesis.status.in_(statuses), Thesis.invalidated_at.is_(None),
        )

    async def lock_current(self, db: AsyncSession, holding_id: uuid.UUID, *, statuses=MONITORABLE_THESIS_STATUSES):
        # Re-read even in a long-lived session (EDGAR). Lock only for the write;
        # a concurrent edit must either finish before comparison or wait for commit.
        rows = await db.execute(
            select(Thesis, Holding)
            .join(Holding, (Holding.id == Thesis.holding_id) & (Holding.user_id == Thesis.user_id))
            .where(*self.current_conditions(statuses), Holding.id == holding_id)
            .options(selectinload(Thesis.user))
            .execution_options(populate_existing=True)
            .with_for_update(of=Thesis)
        )
        for thesis, holding in rows.all():
            if self == self.capture(thesis):
                return thesis, holding
        return None

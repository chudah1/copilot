import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.models.monitoring_event import MonitoringEvent
from app.schemas.calculation import CalculationReceipt


class ClaimEvidenceItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    severity: str
    verdict: str | None
    title: str
    summary: str
    ai_analysis: str | None
    source_url: str | None
    created_at: datetime
    calculation: CalculationReceipt | None = None

    @classmethod
    def from_event(cls, event: MonitoringEvent) -> "ClaimEvidenceItem":
        item = cls.model_validate(event)
        item.calculation = CalculationReceipt.from_event(event)
        return item


class PriorCondition(BaseModel):
    metric: str
    operator: str
    threshold: float
    value_now: float
    held: bool


class PriorClaimDecision(BaseModel):
    decided_at: datetime
    verdict: str
    action: str | None
    resolved_at: datetime | None
    conditions: list[PriorCondition]
    later_warning: bool | None


class ClaimCheckInStateResponse(BaseModel):
    claim_id: uuid.UUID | None
    label: str
    case_section: Literal["why_own_it", "must_remain_true", "what_would_change_my_mind"] | None
    status: str
    last_reviewed_at: datetime | None
    needs_review: bool
    needs_review_reason: str
    supports: list[ClaimEvidenceItem]
    threatens: list[ClaimEvidenceItem]
    neutral: list[ClaimEvidenceItem]
    prior_decision: PriorClaimDecision | None = None


class ThesisCheckInResponse(BaseModel):
    thesis_id: uuid.UUID
    thesis_confidence: str
    claims: list[ClaimCheckInStateResponse]
    needs_review_count: int


class ClaimDecision(BaseModel):
    claim_id: uuid.UUID | None = None
    evidence_ids: list[uuid.UUID] | None = None
    status: Literal["holds", "weakened", "broken"]
    notes: str | None = None


class SubmitClaimReviewsRequest(BaseModel):
    decisions: list[ClaimDecision]
    thesis_action: Literal["keep_lowered", "invalidate", "rewrite"] | None = None
    notes: str | None = None


class SubmitClaimReviewsResponse(BaseModel):
    session_id: uuid.UUID
    thesis_status: str
    thesis_confidence: str

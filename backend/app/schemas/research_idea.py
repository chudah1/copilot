from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field


Ticker = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,19}$")]


def _distinct_tickers(items):
    if len({item.ticker for item in items}) != len(items):
        raise ValueError("Choose distinct companies.")
    return items


class ResearchIdeaQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=5, max_length=500)


class ResearchIdeaCompanyDraft(BaseModel):
    """Model-authored content never includes a source URL."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: Ticker
    name: str = Field(min_length=1, max_length=160)
    role: str = Field(min_length=1, max_length=100)
    connection: str = Field(min_length=1, max_length=350)
    check: str = Field(min_length=1, max_length=350)


class ResearchIdeaCompany(ResearchIdeaCompanyDraft):
    filing_url: str | None = Field(
        default=None,
        pattern=r"^https://www\.sec\.gov/Archives/edgar/data/[0-9]{1,10}/[0-9]{18}/[a-zA-Z0-9][a-zA-Z0-9_-]{0,120}\.html?$",
    )


class ResearchIdea(ResearchIdeaQuestion):
    title: str = Field(min_length=1, max_length=120)
    explanation: str = Field(min_length=1, max_length=500)
    counterpoint: str = Field(min_length=1, max_length=500)
    companies: Annotated[list[ResearchIdeaCompany], AfterValidator(_distinct_tickers)] = Field(min_length=2, max_length=3)
    mode: Literal["guide", "generated"]


class SaveResearchIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: ResearchIdea


class IdeaSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    key: Literal["revenue", "revenue_growth", "operating_margin", "net_income", "operating_cash_flow", "free_cash_flow"]
    period: Literal["ttm", "annual"]


class FollowResearchIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selections: Annotated[list[IdeaSelection], AfterValidator(_distinct_tickers)] = Field(min_length=1, max_length=3)


class IdeaReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: Ticker
    checked_at: AwareDatetime


class ReviewResearchIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[IdeaReviewItem], AfterValidator(_distinct_tickers)] = Field(min_length=1, max_length=3)


class IdeaTrackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticker: str
    reviewed: dict
    latest: dict | None = None
    checked_at: datetime
    failed_at: datetime | None = None


class SavedResearchIdeaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    idea: ResearchIdea
    created_at: datetime
    tracks: list[IdeaTrackResponse] = Field(default_factory=list)

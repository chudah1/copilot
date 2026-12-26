from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResearchIdeaQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=5, max_length=500)


class ResearchIdeaCompanyDraft(BaseModel):
    """Model-authored content never includes a source URL."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: str = Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,19}$")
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
    companies: list[ResearchIdeaCompany] = Field(min_length=2, max_length=3)
    mode: Literal["guide", "generated"]

    @field_validator("companies")
    @classmethod
    def unique_tickers(cls, companies: list[ResearchIdeaCompany]) -> list[ResearchIdeaCompany]:
        if len({company.ticker for company in companies}) != len(companies):
            raise ValueError("Choose distinct companies.")
        return companies


class SaveResearchIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idea: ResearchIdea


class SavedResearchIdeaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    idea: ResearchIdea
    created_at: datetime

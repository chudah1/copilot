from datetime import date, datetime, timezone
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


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
    # Only the server's SEC lookup can add an issuer to a generated answer.
    # Older snapshots and hand-written guides may only have a filing URL.
    cik: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,9}$")
    filing_url: str | None = Field(
        default=None,
        pattern=r"^https://www\.sec\.gov/Archives/edgar/data/[0-9]{1,10}/[0-9]{18}/[a-zA-Z0-9][a-zA-Z0-9_-]{0,120}\.html?$",
    )


class ResearchSource(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=300)
    url: str = Field(max_length=2048)

    @field_validator("url")
    @classmethod
    def public_url(cls, value: str) -> str:
        link = urlsplit(value)
        if (not value.startswith("https://") or re.search(r"[\s\\\x00-\x1f\x7f]", value)
                or not re.fullmatch(r"(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}", link.netloc)
                or link.hostname.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".invalid"))):
            raise ValueError("Expected a public HTTPS source.")
        return value


class ResearchIdea(ResearchIdeaQuestion):
    title: str = Field(min_length=1, max_length=120)
    explanation: str = Field(min_length=1, max_length=500)
    counterpoint: str = Field(min_length=1, max_length=500)
    companies: Annotated[list[ResearchIdeaCompany], AfterValidator(_distinct_tickers)] = Field(min_length=1, max_length=3)
    mode: Literal["guide", "generated", "web", "filing", "market"]
    checked_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    sources: list[ResearchSource] | None = Field(default=None, min_length=1, max_length=6)
    receipt: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def dated_sources(self):
        if self.mode in ("guide", "generated"):
            if self.sources or self.checked_on:
                raise ValueError("Only sourced answers can include citations.")
            if self.mode == "guide" and (self.receipt or any(c.cik for c in self.companies)):
                raise ValueError("Guide issuers are identified by their filings.")
            if self.receipt and not all(c.cik for c in self.companies):
                raise ValueError("A signed outline needs an issuer for each company.")
            return self
        if not self.sources or not self.checked_on or date.fromisoformat(self.checked_on) > datetime.now(timezone.utc).date():
            raise ValueError("A sourced answer needs a check date and citations.")
        if self.mode == "filing" and any(not re.fullmatch(
            r"https://www\.sec\.gov/Archives/edgar/data/\d{1,10}/\d{18}/[\w.-]+\.html?", source.url
        ) for source in self.sources):
            raise ValueError("Expected an SEC filing.")
        if self.mode == "market" and [s.url for s in self.sources] != ["https://www.alphavantage.co/documentation/#dailyadj"]:
            raise ValueError("Expected the daily market data source.")
        return self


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
    next_check: str | None = None
    created_at: datetime
    tracks: list[IdeaTrackResponse] = Field(default_factory=list, validation_alias="verified_tracks")
    unverified_tickers: list[Ticker] | None = None

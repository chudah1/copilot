from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CompanySearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=100)
    directory_only: bool = False


class CompanyMatch(BaseModel):
    ticker: str = Field(pattern=r"^[A-Z0-9][A-Z0-9.-]{0,19}$")
    name: str
    exchange: str = ""


class CompanySearchResponse(BaseModel):
    matches: list[CompanyMatch]
    exact_ticker: str | None = None


class FinancialSource(BaseModel):
    filed_at: date
    period_end: date
    url: str


class ResearchQuestion(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=300)
    period: Literal["annual", "quarterly", "ttm"]
    as_of: date
    period_end: date
    value: float = Field(allow_inf_nan=False)
    sources: list[FinancialSource] = Field(min_length=1, max_length=24)

    @field_validator("question")
    @classmethod
    def require_text(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("Write a question to revisit.")
        return text.strip()


class CaseResearch(BaseModel):
    ticker: str = Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,19}$")
    questions: list[ResearchQuestion] = Field(min_length=1, max_length=3)


class FollowRequest(BaseModel):
    ticker: str = Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,19}$")
    research: CaseResearch | None = None


class FollowReview(BaseModel):
    checked_at: datetime


class NextCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    next_check: str | None = Field(max_length=240)

    @field_validator("next_check")
    @classmethod
    def single_line(cls, value: str | None) -> str | None:
        if value and (len(value.splitlines()) > 1 or "\x00" in value):
            raise ValueError("Keep your next check to one line.")
        return value or None


class ResearchTiming(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: Literal["report", "following"]
    elapsed_ms: int = Field(ge=0, le=3_600_000)


class FollowResponse(BaseModel):
    ticker: str
    company_name: str
    next_check: str | None = None
    questions: list[dict]
    reviewed: list[dict]
    latest: list[dict | None] = Field(validation_alias="verified_latest")
    checked_at: datetime
    failed_at: datetime | None = None
    created_at: datetime


class FinancialMetric(BaseModel):
    key: str
    label: str
    question: str
    definition: str
    value: float | None
    unit: Literal["USD", "percent", "ratio"]
    sources: list[FinancialSource]


class FinancialHistoryPoint(BaseModel):
    period_start: date
    period_end: date
    revenue: float
    revenue_tag: str
    revenue_label: str = "Revenue"
    source: FinancialSource
    net_income: float | None = None
    net_income_tag: str | None = None
    operating_cash_flow: float | None = None
    operating_margin: float | None = None


class CompanyProfile(BaseModel):
    name: str
    description: str | None = None
    industry: str | None = None
    exchange: str | None = None
    fiscal_year_end: str | None = None
    filings_url: str


class ResearchQuote(BaseModel):
    price: float
    date: date
    source: str
    split_basis_verified: bool


class ResearchMultiples(BaseModel):
    market_cap: float
    price_earnings: float | None = None
    price_sales: float | None = None
    price_book: float | None = None
    price_free_cash_flow: float | None = None


class ResearchValuationResponse(BaseModel):
    ticker: str
    company_name: str
    as_of: date
    status: Literal["available", "unavailable", "unsupported"]
    period_start: date | None = None
    period_end: date | None = None
    revenue_tag: str | None = None
    net_income_tag: str | None = None
    revenue: float | None = None
    revenue_label: str = "Revenue"
    net_income: float | None = None
    free_cash_flow: float | None = None
    operating_margin: float | None = None
    revenue_growth: float | None = None
    net_interest_income: float | None = None
    book_equity: float | None = None
    shares: float | None = None
    shares_date: date | None = None
    shares_source: FinancialSource | None = None
    equity_source: FinancialSource | None = None
    financial_sources: dict[str, list[FinancialSource]] = Field(default_factory=dict)
    quote: ResearchQuote | None = None
    multiples: ResearchMultiples | None = None
    quote_mode: Literal["manual", "provider"] = "manual"


class CompanyResearchResponse(BaseModel):
    ticker: str
    company_name: str
    as_of: date
    status: Literal["available", "unavailable", "unsupported"]
    period_start: date | None = None
    period_end: date | None = None
    filed_at: date | None = None
    source_url: str | None = None
    currency: Literal["USD"] = "USD"
    period: Literal["annual", "quarterly", "ttm"] = "annual"
    metrics: list[FinancialMetric] = Field(default_factory=list)
    history: list[FinancialHistoryPoint] = Field(default_factory=list)

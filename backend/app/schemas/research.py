from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class FinancialSource(BaseModel):
    filed_at: date
    period_end: date
    url: str


class FinancialMetric(BaseModel):
    key: str
    label: str
    question: str
    definition: str
    value: float | None
    unit: Literal["USD", "percent", "ratio"]
    sources: list[FinancialSource]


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
    metrics: list[FinancialMetric] = Field(default_factory=list)

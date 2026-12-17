"""Deterministic annual financial snapshots from SEC company facts.

All observations are selected by filing date, not by fiscal period alone.
Historical results use the same code as current results.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
import re
from typing import Any


REVENUE_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
ANNUAL_FORMS = {"10-K", "10-K/A"}


@dataclass(frozen=True)
class Fact:
    value: float
    start: date | None
    end: date
    filed: date
    accession: str
    tag: str


def _facts(data: dict[str, Any], tags: tuple[str, ...], as_of: date, *, annual: bool) -> list[Fact]:
    gaap = data.get("facts", {}).get("us-gaap", {})
    result = []
    for tag in tags:
        records = gaap.get(tag, {}).get("units", {}).get("USD", [])
        for row in records:
            try:
                if row.get("form") not in ANNUAL_FORMS:
                    continue
                end = date.fromisoformat(row["end"])
                filed = date.fromisoformat(row["filed"])
                start = date.fromisoformat(row["start"]) if row.get("start") else None
                value = float(row["val"])
                accession = row["accn"]
                if not isinstance(accession, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not isfinite(value):
                    continue
                if not end <= filed <= as_of:
                    continue
                if annual and (start is None or not 350 <= (end - start).days <= 380):
                    continue
                if not annual and start is not None:
                    continue
                result.append(Fact(value, start, end, filed, accession, tag))
            except (ValueError, KeyError, TypeError, OverflowError):
                continue
    return result


def _pick(facts: list[Fact], tags: tuple[str, ...]) -> Fact | None:
    if not facts:
        return None
    # Prefer the most recent filing, then the canonical revenue/metric tag.
    return max(facts, key=lambda fact: (fact.end, fact.filed, fact.accession, -tags.index(fact.tag)))


def _source(cik: str, fact: Fact) -> dict:
    accession = fact.accession
    return {
        "filed_at": fact.filed,
        "period_end": fact.end,
        "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm",
    }


def build_company_research(ticker: str, cik: str, data: dict[str, Any], as_of: date) -> dict:
    """Use a single annual filing for all current-year facts.

    Never combine annual and quarterly amounts or convert missing facts to zero.
    A later filing can amend an older period only if that filing was available
    at the selected date. Comparisons use the same revenue concept and a
    comparable previous annual period.
    """
    result = {
        "ticker": ticker,
        "company_name": data.get("entityName") or ticker,
        "as_of": as_of,
        "status": "unavailable",
        "period_start": None,
        "period_end": None,
        "filed_at": None,
        "source_url": None,
        "currency": "USD",
        "metrics": [],
    }
    revenue = _pick(_facts(data, REVENUE_TAGS, as_of, annual=True), REVENUE_TAGS)
    if revenue is None:
        return result

    result.update(status="available", period_start=revenue.start, period_end=revenue.end,
                  filed_at=revenue.filed, source_url=_source(cik, revenue)["url"])

    def same_report(tags: tuple[str, ...], *, annual=True) -> Fact | None:
        return _pick([
            fact for fact in _facts(data, tags, as_of, annual=annual)
            if fact.accession == revenue.accession and fact.end == revenue.end
            and (not annual or fact.start == revenue.start)
        ], tags)

    def metric(key: str, label: str, question: str, definition: str, value: float | None, unit: str, *sources: Fact | None):
        source_rows = []
        for fact in sources:
            if fact:
                source = _source(cik, fact)
                if source not in source_rows:
                    source_rows.append(source)
        result["metrics"].append({
            "key": key, "label": label, "question": question,
            "definition": definition, "value": value, "unit": unit,
            "sources": source_rows,
        })

    prior_candidates = [
        fact for fact in _facts(data, (revenue.tag,), as_of, annual=True)
        if 350 <= (revenue.end - fact.end).days <= 380
        and fact.start is not None and revenue.start is not None
        and abs((fact.end - fact.start).days - (revenue.end - revenue.start).days) <= 14
        and fact.filed <= revenue.filed
    ]
    prior = _pick([f for f in prior_candidates if f.accession == revenue.accession], (revenue.tag,)) or _pick(prior_candidates, (revenue.tag,))
    operating = same_report(("OperatingIncomeLoss",))
    income = same_report(("NetIncomeLoss", "ProfitLoss"))
    cash_flow = same_report(("NetCashProvidedByUsedInOperatingActivities",))
    current_assets = same_report(("AssetsCurrent",), annual=False)
    current_liabilities = same_report(("LiabilitiesCurrent",), annual=False)

    metric("revenue", "Revenue", "How much does the business sell?", "Total sales over the financial year, before expenses.", revenue.value, "USD", revenue)
    growth = (revenue.value / prior.value - 1) * 100 if prior and prior.value > 0 else None
    metric("revenue_growth", "Sales growth", "Is the business growing?", "Change in annual sales compared with the previous financial year.", growth, "percent", revenue, prior)
    metric("operating_income", "Operating profit", "Does the business make money from operations?", "Sales minus the costs of running the business, before interest and taxes.", operating.value if operating else None, "USD", operating)
    margin = operating.value / revenue.value * 100 if operating and revenue.value > 0 else None
    metric("operating_margin", "Operating margin", "How much of each sales dollar is left?", "Operating profit divided by revenue. It can be negative when operating costs exceed sales.", margin, "percent", operating, revenue)
    metric("net_income", "Net income", "What is left after expenses?", "Reported profit or loss after expenses, interest and taxes.", income.value if income else None, "USD", income)
    metric("operating_cash_flow", "Operating cash flow", "Does the business generate cash?", "Cash generated or used by day-to-day operations. This is before capital spending.", cash_flow.value if cash_flow else None, "USD", cash_flow)
    liquidity = current_assets.value / current_liabilities.value if current_assets and current_liabilities and current_liabilities.value > 0 else None
    metric("current_ratio", "Current ratio", "Can short-term assets cover short-term bills?", "Current assets divided by current liabilities at year-end. Meaning varies by industry.", liquidity, "ratio", current_assets, current_liabilities)
    return result

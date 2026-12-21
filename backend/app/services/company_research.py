"""Deterministic financial snapshots from SEC company facts.

All observations are selected by filing date, not by fiscal period alone.
Historical results use the same code as current results.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
import re
from typing import Any


REVENUE_TAGS = (
    "RevenuesNetOfInterestExpense",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
ANNUAL_FORMS = {"10-K", "10-K/A"}
PERIODIC_FORMS = ANNUAL_FORMS | {"10-Q", "10-Q/A"}


@dataclass(frozen=True)
class Fact:
    value: float
    start: date | None
    end: date
    filed: date
    accession: str
    tag: str


def _facts(data: dict[str, Any], tags: tuple[str, ...], as_of: date, *, annual: bool, quarterly: bool = False, taxonomy: str = "us-gaap", unit: str = "USD", original_only: bool = False) -> list[Fact]:
    gaap = data.get("facts", {}).get(taxonomy, {})
    result = []
    for tag in tags:
        records = gaap.get(tag, {}).get("units", {}).get(unit, [])
        for row in records:
            try:
                if row.get("form") not in (PERIODIC_FORMS if quarterly else ANNUAL_FORMS):
                    continue
                if original_only and row["form"] != "10-K":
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
                if annual and (start is None or not (65 if quarterly else 350) <= (end - start).days <= 380):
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


def _empty_report(ticker: str, data: dict[str, Any], as_of: date, period: str) -> dict:
    return {
        "ticker": ticker,
        "company_name": data.get("entityName") or ticker,
        "as_of": as_of,
        "period": period,
        "status": "unavailable",
        "period_start": None,
        "period_end": None,
        "filed_at": None,
        "source_url": None,
        "currency": "USD",
        "metrics": [],
        "history": [],
    }


def _annual_report(ticker: str, cik: str, data: dict[str, Any], as_of: date) -> dict:
    """Use a single annual filing for all current-year facts.

    Never combine annual and quarterly amounts or convert missing facts to zero.
    A later filing can amend an older period only if that filing was available
    at the selected date. Comparisons use the same revenue concept and a
    comparable previous annual period.
    """
    result = _empty_report(ticker, data, as_of, "annual")
    revenue = _pick(_facts(data, REVENUE_TAGS, as_of, annual=True), REVENUE_TAGS)
    if revenue is None:
        return result
    latest_income = _pick(_facts(data, ("NetIncomeLoss", "ProfitLoss"), as_of, annual=True), ("NetIncomeLoss", "ProfitLoss"))
    if latest_income and latest_income.end > revenue.end:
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
    capex = same_report(("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"))
    gross_profit = same_report(("GrossProfit",))
    research = same_report(("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"))
    net_interest = same_report(("InterestIncomeExpenseNet",))
    deposits = same_report(("Deposits", "DepositsLiabilities"), annual=False)
    premiums = same_report(("PremiumsEarnedNet",))
    current_assets = same_report(("AssetsCurrent",), annual=False)
    current_liabilities = same_report(("LiabilitiesCurrent",), annual=False)

    bank_revenue = revenue.tag == "RevenuesNetOfInterestExpense"
    metric("revenue", "Net revenue" if bank_revenue else "Revenue", "How much does the business earn?" if bank_revenue else "How much does the business sell?", "Revenue after interest expense, before non-interest expenses." if bank_revenue else "Total sales over the financial year, before expenses.", revenue.value, "USD", revenue)
    growth = (revenue.value / prior.value - 1) * 100 if prior and prior.value > 0 else None
    metric("revenue_growth", "Net revenue growth" if bank_revenue else "Sales growth", "Is the business growing?", "Change in annual revenue compared with the previous financial year.", growth, "percent", revenue, prior)
    if not bank_revenue:
        metric("operating_income", "Operating profit", "Does the business make money from operations?", "Sales minus the costs of running the business, before interest and taxes.", operating.value if operating else None, "USD", operating)
        margin = operating.value / revenue.value * 100 if operating and revenue.value > 0 else None
        metric("operating_margin", "Operating margin", "How much of each sales dollar is left?", "Operating profit divided by revenue. It can be negative when operating costs exceed sales.", margin, "percent", operating, revenue)
    metric("net_income", "Net income", "What is left after expenses?", "Reported profit or loss after expenses, interest and taxes.", income.value if income else None, "USD", income)
    metric("operating_cash_flow", "Operating cash flow", "How much cash moved through operations?" if bank_revenue else "Does the business generate cash?", "Bank operating cash flow includes financial-asset and liability movements and is not a direct measure of financial health." if bank_revenue else "Cash generated or used by day-to-day operations. This is before capital spending.", cash_flow.value if cash_flow else None, "USD", cash_flow)
    liquidity = current_assets.value / current_liabilities.value if current_assets and current_liabilities and current_liabilities.value > 0 else None
    if not bank_revenue:
        metric("current_ratio", "Current ratio", "Can short-term assets cover short-term bills?", "Current assets divided by current liabilities at year-end. Meaning varies by industry.", liquidity, "ratio", current_assets, current_liabilities)
        metric("gross_margin", "Gross margin", "What is left after direct production costs?", "Gross profit divided by revenue.", gross_profit.value / revenue.value * 100 if gross_profit and revenue.value > 0 else None, "percent", gross_profit, revenue)
        metric("free_cash_flow", "Free cash flow", "What is left after capital spending?", "Operating cash flow minus reported payments for property, plant and equipment or productive assets. It is not a stock return.", cash_flow.value - capex.value if cash_flow and capex and capex.value >= 0 else None, "USD", cash_flow, capex)
    if research:
        metric("research_development", "Research and development", "How much is spent developing products?", "Reported research and development expense for the financial year.", research.value, "USD", research)
    if net_interest:
        metric("net_interest_income", "Net interest income", "What does the business earn from interest?", "Reported interest income less interest expense.", net_interest.value, "USD", net_interest)
    if deposits:
        metric("deposits", "Deposits", "How much is held in customer deposits?", "Reported deposit liabilities at period end.", deposits.value, "USD", deposits)
    if premiums:
        metric("insurance_premiums", "Insurance premiums earned", "How much insurance premium revenue was earned?", "Net premiums earned during the reporting period.", premiums.value, "USD", premiums)
    return result


@dataclass(frozen=True)
class Observation:
    value: float
    start: date
    end: date
    tag: str
    facts: tuple[Fact, ...]

    @property
    def filed(self) -> date:
        return max(fact.filed for fact in self.facts)


def _is_quarter(start: date, end: date) -> bool:
    return 76 <= (end - start).days <= 105


def _quarter_observations(facts: list[Fact]) -> list[Observation]:
    """Direct quarter facts and differences of cumulative fiscal-year facts.

    Never subtract across different concepts, currencies, or fiscal-year starts.
    Only use a preceding cumulative report available by the later filing date.
    A 10-K minus the nine-month figure reconstructs the fourth quarter.
    """
    grouped: dict[tuple[str, date], list[Fact]] = {}
    for fact in facts:
        if fact.start is not None:
            grouped.setdefault((fact.tag, fact.start), []).append(fact)
    observations = []
    for (tag, start), group in grouped.items():
        for fact in group:
            if _is_quarter(start, fact.end):
                observations.append(Observation(fact.value, start, fact.end, tag, (fact,)))
                continue
            # Same fiscal-year origin and an immediately preceding YTD endpoint.
            earlier = [
                previous for previous in group
                if previous.filed <= fact.filed and previous.end < fact.end
                and 77 <= (fact.end - previous.end).days <= 106
            ]
            if not earlier:
                continue
            previous = max(earlier, key=lambda f: (f.accession == fact.accession, f.filed, f.end, f.accession))
            observations.append(Observation(
                fact.value - previous.value, previous.end + timedelta(days=1), fact.end, tag, (fact, previous)
            ))
    return observations


def _best_observation(observations: list[Observation], tags: tuple[str, ...]) -> Observation | None:
    if not observations:
        return None
    # Direct reported quarters beat same-date reconstructed amounts.
    return max(observations, key=lambda o: (
        o.end, o.filed, len(o.facts) == 1, -tags.index(o.tag), o.facts[0].accession
    ))


def _quarter_series(data: dict, tags: tuple[str, ...], cutoff: date) -> list[Observation]:
    candidates = _quarter_observations(_facts(data, tags, cutoff, annual=True, quarterly=True))
    by_period: dict[tuple[date, date], list[Observation]] = {}
    for observation in candidates:
        by_period.setdefault((observation.start, observation.end), []).append(observation)
    return sorted(
        (_best_observation(items, tags) for items in by_period.values()),
        key=lambda item: item.end,
    )


def _revenue_windows(data: dict, cutoff: date, end: date, count: int) -> list[Observation]:
    # A company's tag can change over time. Prefer a complete window using
    # one concept over mixing revenue definitions inside a trailing year.
    for tag in REVENUE_TAGS:
        series = _quarter_series(data, (tag,), cutoff)
        parts = _contiguous_quarters(series, end, count)
        if parts:
            return parts
    return []


def _contiguous_quarters(series: list[Observation], end: date, count: int = 4) -> list[Observation]:
    selected = []
    target = end
    for _ in range(count):
        matches = [item for item in series if item.end == target]
        if len(matches) != 1:
            return []
        item = matches[0]
        selected.append(item)
        target = item.start - timedelta(days=1)
    if len({item.tag for item in selected}) != 1:
        return []
    return list(reversed(selected))


def _combine_quarters(parts: list[Observation]) -> Observation | None:
    if not parts:
        return None
    return Observation(sum(p.value for p in parts), parts[0].start, parts[-1].end, parts[0].tag,
                       tuple(dict.fromkeys(fact for part in parts for fact in part.facts)))


def _ttm_from_cumulative(data: dict, tags: tuple[str, ...], cutoff: date, end: date) -> Observation | None:
    """Equivalent TTM calculation: annual + current YTD - prior-year YTD.

    Useful when earlier individual quarters are not tagged in Company Facts.
    Every input must use the same concept, fiscal-year start, and fiscal dates.
    """
    for tag in tags:
        rows = _facts(data, (tag,), cutoff, annual=True, quarterly=True)
        annual = _pick([f for f in rows if f.end <= end and f.start and 350 <= (f.end - f.start).days <= 380], (tag,))
        if not annual:
            continue
        if annual.end == end:
            return Observation(annual.value, annual.start, annual.end, tag, (annual,))
        current = _pick([f for f in rows if f.end == end and f.start == annual.end + timedelta(days=1)], (tag,))
        if current is None:
            continue
        prior = _pick([
            f for f in rows if f.start == annual.start and 350 <= (end - f.end).days <= 380
            and abs((f.end - f.start).days - (end - current.start).days) <= 14
            and f.filed <= current.filed
        ], (tag,))
        if prior is None:
            continue
        start = prior.end + timedelta(days=1)
        if not 350 <= (end - start).days <= 380:
            continue
        return Observation(annual.value + current.value - prior.value, start, end, tag, (annual, current, prior))
    return None


def _period_report(ticker: str, cik: str, data: dict, cutoff: date, period: str) -> dict:
    result = _empty_report(ticker, data, cutoff, period)
    revenue_series = _quarter_series(data, REVENUE_TAGS, cutoff)
    if not revenue_series:
        return result
    latest = revenue_series[-1]
    latest_period = _pick(_facts(data, ("NetIncomeLoss", "ProfitLoss"), cutoff, annual=True, quarterly=True), ("NetIncomeLoss", "ProfitLoss"))
    if latest_period and latest_period.end > latest.end:
        # A newer report exists but its revenue concept is unsupported.
        # Never present stale revenue as the latest quarterly financials.
        return result
    revenue_parts = [latest] if period == "quarterly" else _revenue_windows(data, cutoff, latest.end, 4)
    if revenue_parts:
        latest = revenue_parts[-1]
    revenue = _combine_quarters(revenue_parts)
    if period == "ttm":
        revenue = _ttm_from_cumulative(data, REVENUE_TAGS, cutoff, latest.end) or revenue
    if revenue is None:
        return result

    # An individual quarter and its balance sheet are tied to the selected
    # report; avoid mixing the latest quarter with a stale balance sheet.
    # TTM sums only four contiguous quarters of the same accounting concept.
    def duration(tags: tuple[str, ...]) -> Observation | None:
        if period == "ttm":
            cumulative = _ttm_from_cumulative(data, tags, cutoff, revenue.end)
            if cumulative and cumulative.start == revenue.start:
                return cumulative
        if not revenue_parts:
            return None
        series = _quarter_observations(_facts(data, tags, cutoff, annual=True, quarterly=True))
        parts = []
        for anchor in revenue_parts:
            matches = [
                item for item in series if item.start == anchor.start and item.end == anchor.end
                and item.facts[0].accession == anchor.facts[0].accession
            ]
            picked = _best_observation(matches, tags)
            if not picked:
                return None
            parts.append(picked)
        if len({item.tag for item in parts}) != 1:
            return None
        return _combine_quarters(parts)

    def balance(tags: tuple[str, ...]) -> Fact | None:
        return _pick([
            fact for fact in _facts(data, tags, cutoff, annual=False, quarterly=True)
            if fact.end == latest.end and fact.accession == latest.facts[0].accession
        ], tags)

    def metric(key, label, question, definition, value, unit, *inputs):
        sources = []
        for item in inputs:
            for fact in (item.facts if isinstance(item, Observation) else (item,) if item else ()):
                source = _source(cik, fact)
                if source not in sources:
                    sources.append(source)
        result["metrics"].append({"key": key, "label": label, "question": question,
                                  "definition": definition, "value": value, "unit": unit, "sources": sources})

    result.update(status="available", period_start=revenue.start, period_end=revenue.end,
                  filed_at=revenue.filed, source_url=_source(cik, latest.facts[0])["url"])
    # Prefer the prior-year comparison printed in the selected filing for a
    # quarter. In any case compare the same concept and one fiscal year apart.
    comparable_revenue_series = _quarter_series(data, (revenue.tag,), cutoff)
    prior_candidates = [item for item in comparable_revenue_series if
                        350 <= (revenue.end - item.end).days <= 380 and item.tag == revenue.tag]
    prior = None
    if prior_candidates:
        previous = prior_candidates[-1]
        prior = previous if period == "quarterly" else (
            _ttm_from_cumulative(data, (revenue.tag,), cutoff, previous.end)
            or _combine_quarters(_contiguous_quarters(comparable_revenue_series, previous.end))
        )
        if prior and (prior.tag != revenue.tag or abs((prior.end - prior.start).days - (revenue.end - revenue.start).days) > 14):
            prior = None
    operating = duration(("OperatingIncomeLoss",))
    net = duration(("NetIncomeLoss", "ProfitLoss"))
    cash = duration(("NetCashProvidedByUsedInOperatingActivities",))
    capex = duration(("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"))
    gross = duration(("GrossProfit",))
    research = duration(("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"))
    net_interest = duration(("InterestIncomeExpenseNet",))
    deposits = balance(("Deposits", "DepositsLiabilities"))
    premiums = duration(("PremiumsEarnedNet",))
    assets = balance(("AssetsCurrent",))
    liabilities = balance(("LiabilitiesCurrent",))
    period_label = "quarter" if period == "quarterly" else "four quarters"
    comparison = "same quarter a year earlier" if period == "quarterly" else "preceding four quarters"
    bank_revenue = revenue.tag == "RevenuesNetOfInterestExpense"
    result.update(revenue_tag=revenue.tag, net_income_tag=net.tag if net else None)
    metric("revenue", "Net revenue" if bank_revenue else "Revenue", "How much does the business earn?" if bank_revenue else "How much does the business sell?", "Revenue after interest expense, before non-interest expenses." if bank_revenue else f"Total revenue over the {period_label}, before expenses.", revenue.value, "USD", revenue)
    metric("revenue_growth", "Net revenue growth" if bank_revenue else "Sales growth", "Is the business growing?", f"Change in revenue versus the {comparison}.", (revenue.value / prior.value - 1) * 100 if prior and prior.value > 0 else None, "percent", revenue, prior)
    if not bank_revenue:
        metric("operating_income", "Operating profit", "Does the business make money from operations?", "Reported revenue minus the cost of operations, before interest and tax.", operating.value if operating else None, "USD", operating)
        metric("operating_margin", "Operating margin", "How much of each sales dollar is left?", "Operating profit divided by revenue.", operating.value / revenue.value * 100 if operating and revenue.value > 0 else None, "percent", operating, revenue)
    metric("net_income", "Net income", "What is left after expenses?", "Reported profit or loss after expenses, interest and taxes.", net.value if net else None, "USD", net)
    metric("operating_cash_flow", "Operating cash flow", "How much cash moved through operations?" if bank_revenue else "Does the business generate cash?", "Bank operating cash flow includes financial-asset and liability movements and is not a direct measure of financial health." if bank_revenue else "Cash generated or used by operations. Cumulative cash-flow filings are converted into individual quarters before aggregation.", cash.value if cash else None, "USD", cash)
    if not bank_revenue:
        metric("current_ratio", "Current ratio", "Can short-term assets cover short-term bills?", "Current assets divided by current liabilities at the end of this period, not a sum.", assets.value / liabilities.value if assets and liabilities and liabilities.value > 0 else None, "ratio", assets, liabilities)
        metric("gross_margin", "Gross margin", "What is left after direct production costs?", "Gross profit divided by revenue.", gross.value / revenue.value * 100 if gross and revenue.value > 0 else None, "percent", gross, revenue)
        metric("free_cash_flow", "Free cash flow", "What is left after capital spending?", "Operating cash flow minus reported capital spending. It is not a stock return.", cash.value - capex.value if cash and capex and capex.value >= 0 else None, "USD", cash, capex)
    if research:
        metric("research_development", "Research and development", "How much is spent developing products?", "Reported research and development expense.", research.value, "USD", research)
    if net_interest:
        metric("net_interest_income", "Net interest income", "What does the business earn from interest?", "Reported interest income less interest expense.", net_interest.value, "USD", net_interest)
    if deposits:
        metric("deposits", "Deposits", "How much is held in customer deposits?", "Reported deposit liabilities at period end.", deposits.value, "USD", deposits)
    if premiums:
        metric("insurance_premiums", "Insurance premiums earned", "How much insurance premium revenue was earned?", "Net premiums earned during the reporting period.", premiums.value, "USD", premiums)
    return result


def _annual_history(data: dict, cik: str, cutoff: date) -> list[dict]:
    observations = _facts(data, REVENUE_TAGS, cutoff, annual=True)
    income = _facts(data, ("NetIncomeLoss", "ProfitLoss"), cutoff, annual=True)
    cash = _facts(data, ("NetCashProvidedByUsedInOperatingActivities",), cutoff, annual=True)
    operating = _facts(data, ("OperatingIncomeLoss",), cutoff, annual=True)
    by_end: dict[date, list[Fact]] = {}
    for observation in observations:
        by_end.setdefault(observation.end, []).append(observation)
    history = []
    for end in sorted(by_end)[-8:]:
        revenue = _pick(by_end[end], REVENUE_TAGS)
        if revenue is None:
            continue
        # Display comparable concept and full fiscal-year durations. The
        # cutoff applies to every historical observation, including amendments.
        def matching(rows: list[Fact], tags: tuple[str, ...]) -> Fact | None:
            return _pick([row for row in rows if row.accession == revenue.accession and row.start == revenue.start and row.end == revenue.end], tags)

        profit = matching(income, ("NetIncomeLoss", "ProfitLoss"))
        cash_flow = matching(cash, ("NetCashProvidedByUsedInOperatingActivities",))
        operating_income = matching(operating, ("OperatingIncomeLoss",))
        bank = revenue.tag == "RevenuesNetOfInterestExpense"
        history.append({
            "period_start": revenue.start, "period_end": revenue.end,
            "revenue": revenue.value, "revenue_label": "Net revenue" if bank else "Revenue",
            "revenue_tag": revenue.tag, "source": _source(cik, revenue),
            "net_income": profit.value if profit else None,
            "net_income_tag": profit.tag if profit else None,
            "operating_cash_flow": cash_flow.value if cash_flow else None,
            "operating_margin": 100 * operating_income.value / revenue.value
            if not bank and operating_income and revenue.value > 0 else None,
        })
    return history


def build_company_research(
    ticker: str, cik: str, data: dict[str, Any], as_of: date, period: str = "annual", *,
    fallback_to_annual: bool = False,
) -> dict:
    report = _annual_report(ticker, cik, data, as_of) if period == "annual" else _period_report(ticker, cik, data, as_of, period)
    if fallback_to_annual and period == "ttm" and report["status"] == "unavailable":
        annual = _annual_report(ticker, cik, data, as_of)
        if annual["status"] == "available":
            report = annual
    report["history"] = _annual_history(data, cik, as_of)
    return report

"""Collect independent evidence for a live check or a historical lookback."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.services.coverage import CoveragePassBuilder
from app.services.edgar import (
    build_edgar_candidates,
    build_form4_candidates,
    get_recent_8k_filings,
    get_recent_form4_transactions,
)
from app.services.edgar_extractor import enrich_earnings_candidates
from app.services import news_collector
from app.services.macro_monitoring import collect_macro_evidence
from app.services.macro_series import is_macro_signal
from app.services.market_data import (
    MAX_CURRENT_TRANSCRIPT_AGE_DAYS,
    CompanyData,
    fetch_company_data,
    transcript_fetch_diagnostics,
)
from app.services.monitoring import generate_monitoring_candidates
from app.services.monitoring_gap_writer import write_monitoring_gap
from app.services.news_collector import collect_news_evidence
from app.services.valuation import data_for_holding

logger = logging.getLogger(__name__)

# Bound slow providers independently so the other results can still be saved
# within the five-minute manual check window.
_COMPANY_TIMEOUT = 45
_EVIDENCE_TIMEOUT = 90
_ENRICHMENT_TIMEOUT = 45


async def fetch_monitoring_company(
    ticker: str, cache: dict[str, CompanyData | None] | None = None,
) -> CompanyData | None:
    """Reuse the raw provider response across holdings and proxies in one daily run."""
    ticker = ticker.upper()
    if cache is not None and ticker in cache:
        return cache[ticker]
    try:
        company = await asyncio.wait_for(fetch_company_data(ticker), timeout=_COMPANY_TIMEOUT)
    except Exception as exc:
        logger.warning("Company lookup failed for %s (%s)", ticker, type(exc).__name__)
        company = None
    if cache is not None:
        cache[ticker] = company
    return company


def record_sec_source(coverage: CoveragePassBuilder, name: str, count: int, diagnostics: dict) -> None:
    partial = bool(diagnostics.get("documents_failed") or diagnostics.get("enrichment_failed"))
    if partial:
        diagnostics["status"] = "partial"
    coverage.record_source(
        name, queried=not diagnostics.get("unsupported"), candidates_returned=count,
        details=diagnostics, error="Some SEC filings could not be read." if partial else None,
    )


async def _record_gaps(coverage: CoveragePassBuilder, session_factory: async_sessionmaker) -> None:
    # Store one gap per provider per pass. Never persist raw exceptions (request
    # URLs may contain keys), and don't hold a DB connection during network I/O.
    providers = {
        "qualitative_market_data": "market_data", "earnings_call_transcripts": "market_data",
        "edgar_8k": "edgar", "edgar_form4": "edgar", "gemini_news": "gemini_news",
        "fallback_news": "news_search", "macro_data": "macro_data",
    }
    gaps: dict[str, list[str]] = {}
    for name, row in coverage.sources.items():
        if row.get("error") and row.get("queried") and name in providers:
            gaps.setdefault(providers[name], []).append(f"{name}: {row['error']}")
    if not gaps:
        return
    async with session_factory() as db:
        for provider, messages in gaps.items():
            try:
                await write_monitoring_gap(db, coverage.thesis_id, provider, " ".join(messages), coverage.run_id)
            except Exception:
                logger.warning("Could not record %s gap for %s", provider, coverage.thesis_id)


async def collect_monitoring_sources(
    *, holding, thesis, previous_price: float | None, signal_labels_by_id: dict[str, str],
    signal_descriptors: list[dict[str, str]], coverage: CoveragePassBuilder,
    session_factory: async_sessionmaker, now: datetime,
    ticker_data: dict[str, CompanyData | None] | None = None,
    lookback_days: int | None = None,
) -> tuple[CompanyData | None, list[dict[str, Any]]]:
    """A failed provider must not discard candidates from the other providers.

    The daily batch reuses ticker snapshots, including negative results. Only
    the public provider response is shared; classification stays per thesis.
    """
    ticker = holding.ticker
    # Older interpretation caches may contain a commodity price watch. The
    # ETF's own quote cannot satisfy that watch, even when oil is unavailable.
    # Record scope at collection time; selections can change before the next run.
    coverage.selected_signal_ids = [s["signal_id"] for s in signal_descriptors if s.get("signal_id")]
    macro_ids = {s["signal_id"] for s in signal_descriptors if is_macro_signal(s)}
    # Cached price hints may predate the baseline distinction. Their IDs
    # still link them to the original signal, even at a custom threshold.
    baseline_ids = {s["signal_id"] for s in signal_descriptors if s.get("source") == "floor"}
    interpretation = thesis.interpretation
    if macro_ids and interpretation:
        interpretation = {**interpretation, "watch_hints": [
            hint for hint in interpretation.get("watch_hints") or []
            if isinstance(hint, dict) and hint.get("signal_id") not in macro_ids
        ]}

    async def market():
        company = await fetch_monitoring_company(ticker, ticker_data)
        if company is not None:
            try:
                company = data_for_holding(company, holding)
                # Candidate generation also calls Yahoo's blocking analyst feed.
                # Keep that I/O off the event loop serving SEC and news requests.
                async with asyncio.timeout(_COMPANY_TIMEOUT):
                    rows = await asyncio.to_thread(
                        generate_monitoring_candidates, interpretation, company, previous_price,
                        now=now, transcript_max_age_days=MAX_CURRENT_TRANSCRIPT_AGE_DAYS,
                        signal_labels_by_id=signal_labels_by_id,
                        baseline_signal_ids=baseline_ids,
                    )
                diagnostics = transcript_fetch_diagnostics(company)
                if diagnostics.get("error_quarters"):
                    # Never put provider error bodies or URLs in a user-visible receipt.
                    diagnostics["error_quarters"] = {q: "unavailable" for q in diagnostics["error_quarters"]}
                missing = (company.provider_payload or {}).get("unavailable_components")
                coverage.record_source(
                    "qualitative_market_data", candidates_returned=len(rows),
                    details={"status": "partial", "missing": missing} if missing else None,
                    error="Some company data could not be checked." if missing else None,
                )
                coverage.record_source(
                    "earnings_call_transcripts",
                    queried=bool(diagnostics.get("requested_quarters") or company.earnings_calls),
                    candidates_returned=len(company.earnings_calls or []), details=diagnostics,
                )
                return company, rows
            except Exception as exc:
                logger.warning("Company data unreadable for %s (%s)", ticker, type(exc).__name__)
        coverage.record_source("qualitative_market_data", candidates_returned=0, error="Company data unavailable.")
        coverage.record_source("earnings_call_transcripts", queried=False)
        return None, []

    async def filings(name: str):
        diagnostics = {}
        try:
            if name == "edgar_8k":
                since = (now - timedelta(days=lookback_days)).date() if lookback_days else None
                records = await asyncio.wait_for(
                    get_recent_8k_filings(ticker, since=since, diagnostics=diagnostics), _EVIDENCE_TIMEOUT,
                )
                rows = build_edgar_candidates(ticker, records)
            else:
                records = await asyncio.wait_for(
                    get_recent_form4_transactions(ticker, diagnostics=diagnostics), _EVIDENCE_TIMEOUT,
                )
                rows = build_form4_candidates(ticker, records, now=now)
        except Exception as exc:
            logger.warning("%s failed for %s (%s)", name, ticker, type(exc).__name__)
            coverage.record_source(name, candidates_returned=0, error="SEC filings unavailable.", details=diagnostics)
            return []
        if rows and name == "edgar_8k" and not lookback_days:
            try:
                rows = await asyncio.wait_for(
                    enrich_earnings_candidates(rows, thesis, diagnostics=diagnostics), _ENRICHMENT_TIMEOUT,
                )
            except Exception:
                # Keep the original filing even if extracting earnings failed.
                diagnostics["enrichment_failed"] = True
        record_sec_source(coverage, name, len(rows), diagnostics)
        return rows

    async def news():
        report = {}
        try:
            async with asyncio.timeout(_EVIDENCE_TIMEOUT):
                rows = await collect_news_evidence(
                    ticker, holding.name or ticker, signal_descriptors,
                    diagnostics=report, **({"days_back": lookback_days} if lookback_days else {}),
                )
        except Exception as exc:
            logger.warning("News lookup failed for %s (%s)", ticker, type(exc).__name__)
            message = "News search unavailable."
            if "RESOURCE_EXHAUSTED" in str(exc):
                message += " RESOURCE_EXHAUSTED"
            report.update(queried=True, error=message)
            report.setdefault("details", {})["status"] = "unavailable"
            rows = []
        coverage.record_source("gemini_news", candidates_returned=len(rows), **report)
        # The primary search is company-specific. Explicit external drivers
        # need a separate query whether or not the primary search succeeded.
        backup_company = bool(report.get("error")) or report.get("queried") is False
        if not signal_descriptors or not (backup_company or macro_ids):
            return rows
        backup = {}
        try:
            extra = await news_collector.collect_fallback_news(
                ticker, holding.name or ticker, signal_descriptors,
                include_company=backup_company, days_back=lookback_days or 7, diagnostics=backup,
            )
        except Exception as exc:
            logger.warning("Fallback news failed for %s (%s)", ticker, type(exc).__name__)
            backup = {"queried": True, "error": "Backup news search unavailable."}
            extra = []
        coverage.record_source("fallback_news", candidates_returned=len(extra), **backup)
        return rows + extra

    # Form 4 and earnings extraction are live-only; the lookback can span
    # many filings. Keep candidate order deterministic regardless of latency.
    sources = [filings("edgar_8k")]
    if not lookback_days:
        sources.append(filings("edgar_form4"))
        if macro_ids:
            sources.append(collect_macro_evidence(
                signal_descriptors, coverage=coverage, now=now, session_factory=session_factory,
            ))
    (company, candidates), *other_sources = await asyncio.gather(market(), *sources, news())
    for rows in other_sources:
        candidates.extend(rows)
    await _record_gaps(coverage, session_factory)
    return company, candidates

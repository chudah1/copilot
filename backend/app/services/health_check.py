import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.models.holding import Holding
from app.models.thesis import Thesis
from app.services.ai_monitor import classify_event
from app.services.market_data import CompanyData, fetch_company_data, transcript_fetch_diagnostics
from app.services.valuation import data_for_holding, previous_market_price
from app.services.monitoring import (
    RuleCheckResult,
    check_metric_watch_hints,
    company_metric_matches_signal_scope,
    generate_monitoring_candidates,
)

logger = logging.getLogger(__name__)


@dataclass
class ClassifiedCandidate:
    event_type: str
    description: str
    severity: str | None = None
    ai_analysis: str | None = None


@dataclass
class HealthCheckResult:
    ticker: str
    current_price: float | None = None
    sector: str | None = None
    pe_ratio: float | None = None
    market_cap: float | None = None
    upcoming_earnings_date: datetime | None = None
    recent_earnings_surprise_pct: float | None = None
    candidates: list[ClassifiedCandidate] = field(default_factory=list)
    watch_hints_status: list[RuleCheckResult] = field(default_factory=list)
    recent_news_count: int = 0
    coverage_status: str = "unavailable"
    thesis_assessment: str = "unavailable"
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _assess(candidates: list[ClassifiedCandidate]) -> str:
    """Derive overall assessment from classified candidates."""
    severities = {c.severity for c in candidates if c.severity}
    if "thesis_breaking" in severities:
        return "review_needed"
    if "warning" in severities:
        return "watch"
    if candidates:
        return "watch"
    return "all_clear"


def _market_values(company_data: CompanyData) -> dict[str, float]:
    market_values = {
        "revenue_growth_yoy": company_data.revenue_growth_yoy,
        "earnings_growth_yoy": company_data.earnings_growth_yoy,
        "pe_ratio": company_data.pe_ratio,
        "dividend_yield": company_data.dividend_yield,
    }
    return {key: value for key, value in market_values.items() if value is not None}


async def _classify_candidates(
    thesis: Thesis,
    raw_candidates: list[dict],
    ticker: str | None = None,
    company_name: str | None = None,
    sector: str | None = None,
    investor_profile: str | None = None,
) -> list[ClassifiedCandidate]:
    classified: list[ClassifiedCandidate] = []
    for candidate in raw_candidates:
        description = candidate.get("description", "")

        classification_failed = False
        try:
            result = await classify_event(
                calculation_rules=getattr(thesis, "calculation_rules", None),
                why_own_it=thesis.why_own_it,
                must_remain_true=thesis.must_remain_true,
                what_would_change_my_mind=thesis.what_would_change_my_mind,
                ai_summary=thesis.ai_summary,
                event_description=description,
                ticker=ticker,
                company_name=company_name,
                sector=sector,
                investor_profile=investor_profile,
            )
        except Exception:
            logger.exception("Health check classification failed for thesis %s", thesis.id)
            result = None
            classification_failed = True

        # A clean None means classify_event judged the candidate irrelevant — drop it.
        # An exception means we couldn't reach a verdict; degrade gracefully by keeping the
        # raw candidate (no severity / analysis) so real signal isn't silently dropped.
        if result is None and not classification_failed:
            continue

        classified.append(
            ClassifiedCandidate(
                event_type=candidate.get("event_type", "unknown"),
                description=description,
                severity=result.severity if result is not None else None,
                ai_analysis=result.analysis if result is not None else None,
            )
        )
    return classified


async def run_health_check(
    thesis: Thesis,
    holding: Holding,
    *,
    signal_labels_by_id: dict[str, str] | None = None,
) -> HealthCheckResult:
    """Run a stateless health check for a single thesis against live market data."""
    company_data: CompanyData | None = None
    try:
        company_data = await fetch_company_data(holding.ticker)
    except Exception:
        logger.exception("Failed to fetch company data for %s", holding.ticker)

    if company_data is None:
        return HealthCheckResult(ticker=holding.ticker)

    company_data = data_for_holding(company_data, holding)
    raw_candidates = await asyncio.to_thread(
        generate_monitoring_candidates,
        thesis.interpretation,
        company_data,
        previous_market_price(holding),
        signal_labels_by_id=signal_labels_by_id,
    )

    classified = await _classify_candidates(
        thesis,
        raw_candidates,
        ticker=holding.ticker,
        company_name=holding.name,
        sector=company_data.sector,
        investor_profile=thesis.interpretation.get("investor_profile") if thesis.interpretation else None,
    )
    watch_hints_status = [
        result
        for result in check_metric_watch_hints(thesis.interpretation, _market_values(company_data))
        if company_metric_matches_signal_scope(
            result.metric,
            (signal_labels_by_id or {}).get(str(result.signal_id)),
            ticker=company_data.ticker,
            company_name=company_data.name,
        )
    ]

    # Candidates that failed classification are kept (severity=None) so _assess still
    # surfaces them as "watch" rather than silently collapsing to all_clear.
    assessment = _assess(classified)
    diagnostics = transcript_fetch_diagnostics(company_data)
    partial = bool(
        (company_data.provider_payload or {}).get("unavailable_components")
        or diagnostics.get("error_quarters")
        or diagnostics.get("unusable_quarters")
    )
    if assessment == "all_clear":
        if any(hint.breached for hint in watch_hints_status):
            assessment = "watch"
        elif partial:
            assessment = "partial"

    return HealthCheckResult(
        ticker=holding.ticker,
        current_price=company_data.current_price,
        sector=company_data.sector,
        pe_ratio=company_data.pe_ratio,
        market_cap=company_data.market_cap,
        upcoming_earnings_date=company_data.upcoming_earnings_date,
        recent_earnings_surprise_pct=company_data.recent_earnings_surprise_pct,
        candidates=classified,
        watch_hints_status=watch_hints_status,
        recent_news_count=len(company_data.news_items),
        coverage_status="partial" if partial else "complete",
        thesis_assessment=assessment,
    )

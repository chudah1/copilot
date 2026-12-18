"""Compare like-for-like SEC figures, independently of the portfolio alert pipeline."""
import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from app.database import async_session
from app.models.research_follow import ResearchFollow
from app.schemas.research import CompanyResearchResponse, FollowRequest
from app.services.case_research import research_metadata
from app.services.company_research import build_company_research
from app.services.edgar import get_company_facts

logger = logging.getLogger(__name__)


def latest_figures(ticker, company, period, reports):
    if period not in reports:
        cik, facts = company
        today = datetime.now(timezone.utc).date()
        report = CompanyResearchResponse.model_validate(build_company_research(ticker, cik, facts, today, period))
        reports[period] = {
            metric.key: {
                **metric.model_dump(mode="json", exclude={"definition"}),
                "period": period, "as_of": today.isoformat(), "period_end": report.period_end.isoformat(),
            }
            for metric in report.metrics
            if metric.value is not None and metric.sources and report.period_end
        }
    return reports[period]


def compare_questions(ticker, company, questions, reports):
    latest = []
    for question in questions:
        figure = latest_figures(ticker, company, question["period"], reports).get(question["key"])
        # Never compare a different accounting definition or silently roll back a period.
        if (not figure or figure["label"] != question["label"] or figure["unit"] != question["unit"]
                or figure["period_end"] < question["period_end"]):
            latest.append(None)
        else:
            latest.append({**figure, "question": question["question"]})
    return latest


async def create_follow(user_id, body: FollowRequest) -> ResearchFollow:
    try:
        company = await get_company_facts(body.ticker)
    except Exception:
        raise HTTPException(503, "We couldn't load the filings. Try again shortly.") from None
    if not company:
        raise HTTPException(422, "We don’t have financial filings for this ticker.")
    reports = {}
    if body.research:
        metadata = await research_metadata(body.ticker, body.research, company=company)
        questions = metadata["research_questions"]
    else:
        for period in ("ttm", "quarterly", "annual"):
            figures = latest_figures(body.ticker, company, period, reports)
            if figures:
                break
        questions = [figures[k] for k in ("revenue_growth", "net_income", "operating_cash_flow", "revenue") if k in figures][:3]
        if not questions:
            raise HTTPException(422, "There are no comparable figures to follow yet.")
    latest = compare_questions(body.ticker, company, questions, reports)
    return ResearchFollow(
        user_id=user_id, ticker=body.ticker, company_name=(company[1].get("entityName") or body.ticker)[:255],
        questions=questions, reviewed=questions, latest=latest, checked_at=datetime.now(timezone.utc),
    )


async def refresh_follows():
    """Fetch once per ticker and compute each period once, regardless of follower count."""
    async with async_session() as db:
        tickers = list(await db.scalars(select(ResearchFollow.ticker).distinct()))
    failures = 0
    for ticker in tickers:
        try:
            company = await get_company_facts(ticker)
            if not company:
                failures += 1
                continue
            reports = {}
            async with async_session() as db:
                rows = await db.scalars(select(ResearchFollow).where(ResearchFollow.ticker == ticker).with_for_update())
                for row in rows:
                    row.latest = compare_questions(ticker, company, row.reviewed, reports)
                    row.checked_at = datetime.now(timezone.utc)
                await db.commit()
        except Exception:
            failures += 1
            logger.exception("Could not refresh followed company %s", ticker)
    if failures:
        raise RuntimeError(f"Could not refresh {failures} followed companies")

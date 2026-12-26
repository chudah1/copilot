"""Verify the filing snapshot before attaching it to a user's decision trail."""

from datetime import datetime, timezone

from fastapi import HTTPException

from app.schemas.research import CaseResearch, CompanyResearchResponse
from app.services.company_research import build_company_research
from app.services.edgar import get_company_facts
from app.services.trading212 import canonical_ticker


async def research_metadata(ticker: str, research: CaseResearch | None, *, company: tuple | None = None) -> dict:
    if research is None:
        return {}
    listing = canonical_ticker(ticker)
    if canonical_ticker(research.ticker) != listing:
        raise HTTPException(422, "These questions belong to a different stock.")
    today = datetime.now(timezone.utc).date()
    if any(q.as_of > today for q in research.questions):
        raise HTTPException(422, "Choose today's date or an earlier date.")

    try:
        company = company or await get_company_facts(listing)
    except Exception:
        raise HTTPException(503, "We couldn't verify the filings. Please try again.") from None
    if not company:
        raise HTTPException(409, "We couldn't match this position to the original filings.")

    cik, facts = company
    reports = {}
    saved = []
    seen = set()
    for q in research.questions:
        snapshot = (q.as_of, q.period)
        identity = (snapshot, q.key)
        if identity in seen:
            raise HTTPException(422, "Select each finding only once.")
        seen.add(identity)
        if snapshot not in reports:
            reports[snapshot] = CompanyResearchResponse.model_validate(
                build_company_research(research.ticker, cik, facts, q.as_of, q.period)
            )
        report = reports[snapshot]
        metric = next((m for m in report.metrics if m.key == q.key), None)
        if (report.status != "available" or report.period_end != q.period_end
                or not metric or metric.value != q.value or metric.sources != q.sources):
            raise HTTPException(409, "The filing or figure has changed. Reopen the report and select it again.")
        saved.append({
            **q.model_dump(mode="json", exclude={"sources"}),
            "label": metric.label, "unit": metric.unit,
            "sources": [source.model_dump(mode="json") for source in metric.sources],
        })
    return {"research_questions": saved}

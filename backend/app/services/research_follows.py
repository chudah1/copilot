"""Compare like-for-like SEC figures, independently of the portfolio alert pipeline."""
import logging
from datetime import datetime, timezone
from math import isfinite

from fastapi import HTTPException
from sqlalchemy import select, update

from app.database import async_session
from app.models.research_follow import ResearchFollow, figures_cik
from app.models.saved_research_idea import IdeaTrack, SavedResearchIdea
from app.models.user import User
from app.services.user_preferences import get_user_prefs
from app.services.following_email import (
    changes, claim_delivery, delivery_keys, idea_changed, mark_delivered, send_following_alert,
)
from app.services.work_lease import release_lease
from app.schemas.research import CompanyResearchResponse, FollowRequest
from app.services.case_research import research_metadata
from app.services.company_research import build_company_research
from app.services.edgar import get_company_facts
from app.services.issuer_identity import company_cik

logger = logging.getLogger(__name__)


def latest_figures(ticker, company, period, reports):
    if period not in reports:
        cik, facts = company
        today = datetime.now(timezone.utc).date()
        report = CompanyResearchResponse.model_validate(build_company_research(ticker, cik, facts, today, period))
        if report.status != "available" or report.period != period or not report.period_end:
            reports[period] = {}
            return reports[period]
        reports[period] = {
            metric.key: {
                **metric.model_dump(mode="json", exclude={"definition"}),
                "period": period, "as_of": today.isoformat(), "period_end": report.period_end.isoformat(),
            }
            for metric in report.metrics
            if metric.value is not None and isfinite(metric.value) and metric.sources
        }
    return reports[period]


def compare_questions(ticker, company, questions, reports):
    issuer = company_cik(company)
    if not issuer or figures_cik(questions) != issuer:
        return [None] * len(questions)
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


def _filing_order(figure):
    return figure["period_end"], max(s["filed_at"] for s in figure["sources"])


def _check_idea(track: IdeaTrack, idea: dict, company, issuer: str, reports, now: datetime):
    latest = None
    if issuer == track.verified_cik(idea):
        [latest] = compare_questions(track.ticker, company, [track.reviewed], reports)
    # A stale feed can also undo an *unreviewed* period or a later amendment.
    if (not latest or figures_cik([latest]) != issuer
            or _filing_order(latest) < _filing_order(track.latest or track.reviewed)):
        track.failed_at = now
        return
    track.latest = latest
    track.checked_at = now
    track.failed_at = None


async def create_follow(user_id, body: FollowRequest) -> ResearchFollow:
    try:
        company = await get_company_facts(body.ticker)
    except Exception:
        raise HTTPException(503, "We couldn't load the filings. Try again shortly.") from None
    if not company:
        raise HTTPException(422, "We don’t have financial filings for this ticker.")
    issuer = company_cik(company)
    if not issuer:
        raise HTTPException(409, "We couldn’t verify which company filed these figures.")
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
    if figures_cik(questions) != issuer:
        raise HTTPException(409, "We couldn’t match these questions to the company’s filings.")
    latest = compare_questions(body.ticker, company, questions, reports)
    return ResearchFollow(
        user_id=user_id, ticker=body.ticker, company_name=(company[1].get("entityName") or body.ticker)[:255],
        questions=questions, reviewed=questions, latest=latest, notified=latest, checked_at=datetime.now(timezone.utc),
    )


async def _deliver_updates(user_id, issuers):
    async with async_session() as db:
        key, token = await claim_delivery(db, user_id, datetime.now(timezone.utc))
        if not token:
            # A digest is in flight. Unsent changes remain eligible at the next refresh.
            return True
        user = await db.get(User, user_id, with_for_update=True)
        if not user:
            return True
        prefs = get_user_prefs(user)
        if not prefs.company_alerts_enabled and prefs.idea_delivery != "changes":
            return True
        # Re-read after refresh: a review, unfollow or second worker may have won.
        rows = await db.scalars(select(ResearchFollow).where(
            ResearchFollow.user_id == user_id, ResearchFollow.ticker.in_(issuers.keys())
        ).order_by(ResearchFollow.ticker).with_for_update())
        # An idea can qualify for an email even if the ordinary follow belongs
        # to a previous owner of the same ticker (or vice versa).
        companies = [row for row in rows if (prefs.company_alerts_enabled or prefs.company_digest_enabled)
                     and row.issuer_cik == issuers[row.ticker] and changes(row, alerts=True)]
        tracks = await db.execute(
            select(IdeaTrack, SavedResearchIdea.idea)
            .join(SavedResearchIdea, SavedResearchIdea.id == IdeaTrack.idea_id)
            .where(SavedResearchIdea.user_id == user_id, IdeaTrack.ticker.in_(issuers.keys()))
            .order_by(IdeaTrack.idea_id, IdeaTrack.ticker)
            .with_for_update(of=IdeaTrack)
        )
        tracked = [(track, idea["title"]) for track, idea in tracks
                   if prefs.idea_delivery != "app" and track.verified_cik(idea) == issuers[track.ticker]
                   and idea_changed(track, alerts=True)]
        pending = companies if prefs.company_alerts_enabled else []
        ideas = tracked if prefs.idea_delivery == "changes" else []
        if not pending and not ideas:
            return True
        if not await send_following_alert(user, pending, ideas=ideas):
            return False
        mark_delivered(companies, tracked, delivery_keys(pending, ideas))
        await release_lease(db, key, token)
        await db.commit()
        return True


async def _refresh_ticker(ticker):
    company = await get_company_facts(ticker)
    issuer = company_cik(company)
    if not issuer:
        raise ValueError("Could not verify SEC issuer")
    reports = {}
    changed_users = set()
    async with async_session() as db:
        rows = await db.execute(select(ResearchFollow, User).join(
            User, User.id == ResearchFollow.user_id
        ).where(ResearchFollow.ticker == ticker).with_for_update(of=ResearchFollow))
        tracks = await db.execute(
            select(IdeaTrack, User, SavedResearchIdea.idea)
            .join(SavedResearchIdea, SavedResearchIdea.id == IdeaTrack.idea_id)
            .join(User, User.id == SavedResearchIdea.user_id)
            .where(IdeaTrack.ticker == ticker)
            .with_for_update(of=IdeaTrack)
        )
        now = datetime.now(timezone.utc)
        for row, user in rows:
            if row.issuer_cik != issuer or figures_cik(row.reviewed) != issuer:
                # Keep the last good observation and timestamp, never rebind by ticker.
                row.failed_at = now
                continue
            figures = compare_questions(ticker, company, row.reviewed, reports)
            # A stale feed must not undo an unread amendment or roll back a
            # figure we already emailed before a partial coverage gap.
            for i, (new, prior, sent, old) in enumerate(zip(
                figures, row.verified_latest, row.notified or row.reviewed, row.reviewed, strict=True
            )):
                if new and (
                    figures_cik([new]) != issuer
                    or _filing_order(new) < _filing_order(prior or sent or old)
                ):
                    figures[i] = None
            if not any(figures):
                row.failed_at = now
                continue
            row.latest = figures
            row.checked_at = now
            row.failed_at = None
            if changes(row, alerts=True) and get_user_prefs(user).company_alerts_enabled:
                changed_users.add(row.user_id)
        for track, user, idea in tracks:
            _check_idea(track, idea, company, issuer, reports, now)
            if idea_changed(track, alerts=True) and get_user_prefs(user).idea_delivery == "changes":
                changed_users.add(user.id)
        await db.commit()
    return issuer, changed_users


async def refresh_follows():
    """Fetch once per ticker and compute each period once, regardless of follower count."""
    async with async_session() as db:
        tickers = list(await db.scalars(select(ResearchFollow.ticker).union(select(IdeaTrack.ticker))))
    failures = 0
    recipients = {}
    for ticker in tickers:
        started = datetime.now(timezone.utc)
        try:
            issuer, changed_users = await _refresh_ticker(ticker)
            for user_id in changed_users:
                recipients.setdefault(user_id, {})[ticker] = issuer
        except Exception:
            failures += 1
            logger.exception("Could not refresh followed company %s", ticker)
            # Preserve every last good comparison, including unreviewed changes.
            try:
                async with async_session() as db:
                    failed_at = datetime.now(timezone.utc)
                    for model in (ResearchFollow, IdeaTrack):
                        await db.execute(update(model).where(
                            model.ticker == ticker, model.checked_at <= started
                        ).values(failed_at=failed_at))
                    await db.commit()
            except Exception:
                logger.exception("Could not record failed follow check for %s", ticker)
    failed_emails = 0
    for user_id, issuers in recipients.items():
        try:
            if not await _deliver_updates(user_id, issuers):
                failed_emails += 1
        except Exception:
            failed_emails += 1
            logger.exception("Following email failed for user %s", user_id)
    if failures or failed_emails:
        raise RuntimeError(f"Following: {failures} refreshes and {failed_emails} emails failed")

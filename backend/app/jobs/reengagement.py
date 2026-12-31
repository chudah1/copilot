"""One reminder for an open review after 14 days without a confirmed visit."""
import logging
from datetime import datetime, timedelta, timezone
from html import escape

from sqlalchemy import or_, select

from app.config import settings
from app.database import async_session
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.onboarding_state import OnboardingState
from app.models.thesis import Thesis
from app.models.user import User
from app.services.email import send_onboarding_email
from app.services.evidence_alert import EvidenceAlert, evidence_review_path
from app.services.noise_filter import candidate_event_date
from app.services.open_loops import list_open_loops
from app.services.user_preferences import get_user_prefs

logger = logging.getLogger(__name__)

INACTIVE_DAYS = 14
FRESH_DAYS = 7


def _eligible(now: datetime):
    cutoff = now - timedelta(days=INACTIVE_DAYS)
    return (
        User.email.isnot(None),
        OnboardingState.reengagement_email_sent_at.is_(None),
        or_(OnboardingState.last_email_sent_at.is_(None), OnboardingState.last_email_sent_at < now - timedelta(days=1)),
        # No backfill from login or registration: older accounts without a
        # confirmed foreground visit aren't eligible. A new login always vetoes.
        User.last_foreground_at < cutoff,
        or_(User.last_seen_at.is_(None), User.last_seen_at < cutoff),
    )


async def _send_if_due(user_id, now):
    fresh_since = now - timedelta(days=FRESH_DAYS)
    async with async_session() as db:
        row = (await db.execute(
            select(User, OnboardingState)
            .join(OnboardingState, OnboardingState.user_id == User.id)
            .where(User.id == user_id, *_eligible(now))
        )).one_or_none()
        if not row:
            return
        user, state = row
        prefs = get_user_prefs(user)
        if not prefs.email_enabled:
            return
        levels = ["thesis_breaking"] if prefs.notification_sensitivity == "thesis_breaking_only" else ["thesis_breaking", "warning"]
        candidates = (await db.execute(
            select(MonitoringEvent, Holding)
            .join(MonitoringEvent.holding)
            .join(MonitoringEvent.thesis)
            .where(
                Holding.user_id == user.id, Holding.quantity > 0,
                Thesis.user_id == user.id, Thesis.holding_id == Holding.id,
                Thesis.status.in_(("active", "needs_review")), Thesis.invalidated_at.is_(None),
                MonitoringEvent.event_type.not_in(("monitoring_inactive", "upcoming_earnings")),
                MonitoringEvent.severity.in_(levels),
                MonitoringEvent.verdict.in_(("threatens", "review")),
                MonitoringEvent.created_at.between(fresh_since, now),
                ~MonitoringEvent.reviews.any(),
            )
            .order_by(MonitoringEvent.created_at.desc())
        )).all()
        if not candidates:
            return

        # Share the dashboard's rules for snoozes, rewritten cases, decisions
        # and how many warnings actually warrant a review.
        open_reviews = {
            loop.cta_href for loop in await list_open_loops(db, user=user, now=now)
            if loop.loop_type == "claim_review"
        }
        for event, holding in candidates:
            if evidence_review_path(holding.ticker, event.id) not in open_reviews:
                continue
            # A fresh check may have rediscovered an old article. Both the
            # source and the event must be from this week, after the visit.
            raw = (event.raw_data or {}).get("evidence") or {}
            published = candidate_event_date({"evidence": {**raw, "date": raw.get("date") or raw.get("event_date")}})
            if not published or not fresh_since <= published <= now:
                continue
            subject = f"{holding.ticker}: an open review"
            html = _build_reengagement_html(holding.ticker, holding.name, event)
            if await send_onboarding_email(user.email, subject, html, idempotency_key=f"reengagement/{state.id}"):
                state.reengagement_email_sent_at = now
                state.last_email_sent_at = now
                await db.commit()
            return


async def run_reengagement() -> None:
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        ids = list(await db.scalars(
            select(User.id).join(OnboardingState, OnboardingState.user_id == User.id).where(*_eligible(now))
        ))
    for user_id in ids:
        try:
            await _send_if_due(user_id, now)
        except Exception:
            logger.exception("Re-engagement job failed for user %s", user_id)


def _build_reengagement_html(ticker: str, name: str | None, event: MonitoringEvent) -> str:
    company = escape(name or ticker)
    ticker_escaped = escape(ticker)
    alert = EvidenceAlert.from_event(ticker, event)
    position_url = escape(settings.frontend_url.rstrip("/") + alert.review_path)
    what_happened = escape(alert.fact)

    return f"""
    <div style="font-family:Georgia,serif;max-width:600px;margin:0 auto;background:#faf8f5;padding:40px 32px;">
      <p style="font-size:11px;letter-spacing:0.15em;text-transform:uppercase;color:#8b7355;margin:0 0 24px;">
        penKeep
      </p>
      <h2 style="font-size:22px;font-weight:normal;color:#2c1810;margin:0 0 16px;font-style:italic;">
        {ticker_escaped}: an open review
      </h2>
      <p style="font-size:15px;line-height:1.7;color:#5c4a2a;margin:0 0 16px;">
        You have an open question about {company}:
      </p>
      <div style="background:#f0ebe3;border-left:3px solid #8b7355;padding:16px 20px;margin:0 0 24px;">
        <p style="margin:0;font-size:14px;line-height:1.6;color:#2c1810;">{what_happened}</p>
      </div>
      <p style="font-size:15px;line-height:1.7;color:#5c4a2a;margin:0 0 24px;">
        Does this change why you own {ticker_escaped}?
      </p>
      <a href="{position_url}" style="display:inline-block;background:#2c1810;color:#faf8f5;text-decoration:none;
         padding:12px 24px;font-size:13px;letter-spacing:0.1em;text-transform:uppercase;">
        Review {ticker_escaped} →
      </a>
      <p style="margin:32px 0 0;font-size:11px;color:#8b7355;">
        This is a one-time reminder. <a href="{escape(settings.frontend_url.rstrip('/'))}/settings">Email settings</a>
      </p>
    </div>
    """

"""Immediate monitoring alerts.

The monitoring pipelines queue an email with the strongest newly persisted
item and attempt delivery after the transaction commits. Warning emails follow
the user's sensitivity setting; thesis-breaking emails always qualify while
email is enabled.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Iterable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.thesis import Thesis
from app.services.evidence_alert import EvidenceAlert
from app.services.user_preferences import get_user_prefs

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MonitoringAlert:
    to_email: str
    ticker: str
    severity: str
    summary: str
    evidence: EvidenceAlert | None = None
    event_id: UUID | None = None


def _clean(ticker: str) -> str:
    return ticker.replace("_US_EQ", "").replace("_EQ", "")


def prepare_monitoring_alert(
    *,
    email: str | None,
    preferences: dict | None,
    ticker: str,
    status_before: str,
    persisted_events: Iterable,
) -> MonitoringAlert | None:
    """Select one alert from events that were actually persisted by this pass.

    A position already awaiting a decision does not fire another immediate
    alert. That transition is the dedupe boundary; new evidence still remains
    available in the app and digest.
    """
    if not email or (preferences or {}).get("email_enabled", True) is False:
        return None
    if status_before not in {"active", "draft"}:
        return None

    sensitivity = (preferences or {}).get("notification_sensitivity", "all")
    candidates = []
    for event in persisted_events:
        severity = getattr(event, "severity", None)
        verdict = getattr(event, "verdict", None)
        if verdict in {"supports", "neutral"}:
            continue
        if severity == "thesis_breaking":
            priority = 0
        elif severity == "warning" and sensitivity == "all":
            priority = 1
        else:
            continue
        candidates.append((priority, event))

    if not candidates:
        return None

    _, event = min(candidates, key=lambda item: item[0])
    summary = next(
        (
            value.strip()
            for value in (
                getattr(event, "ai_analysis", None),
                getattr(event, "evidence_summary", None),
                getattr(event, "summary", None),
            )
            if isinstance(value, str) and value.strip()
        ),
        "New evidence is testing a reason you wrote for owning this position.",
    )
    return MonitoringAlert(
        to_email=email,
        ticker=_clean(ticker),
        severity=event.severity,
        summary=summary,
        evidence=EvidenceAlert.from_event(ticker, event) if getattr(event, "id", None) else None,
        event_id=getattr(event, "id", None),
    )


def event_requires_post_earnings_email(event: MonitoringEvent) -> bool:
    """Only adverse evidence should interrupt the user after earnings."""
    return (
        event.severity in {"warning", "thesis_breaking"}
        and event.verdict not in {"supports", "neutral"}
    )


async def enqueue_monitoring_alert(
    db: AsyncSession, *, thesis: Thesis, holding: Holding, status_before: str,
    persisted_events: list[MonitoringEvent], post_earnings: bool = False,
) -> UUID | None:
    """Queue at most one message in the transaction that owns the new events."""
    if not persisted_events:
        return None
    user = thesis.user
    if not user or not user.email:
        return None
    # Interpret legacy values (including string booleans) just as delivery does.
    prefs = get_user_prefs(user)
    if not prefs.email_enabled:
        return None
    from app.services.email_outbox import enqueue_email

    if post_earnings:
        if not prefs.earnings_alerts:
            return None
        adverse = [event for event in persisted_events if event_requires_post_earnings_email(event)]
        if not adverse:
            return None
        from app.services.email import build_post_earnings_email

        strongest = min(adverse, key=lambda event: event.severity != "thesis_breaking")
        count = len(adverse)
        ticker = holding.ticker
        subject = f"{ticker} reported — {count} signal{'s' if count != 1 else ''} affected your reason"
        html = build_post_earnings_email(ticker, holding.name, count, EvidenceAlert.from_event(ticker, strongest))
        return await enqueue_email(
            db, user_id=thesis.user_id, kind="earnings", key=f"earnings:{strongest.id}",
            event_id=strongest.id, payload={"subject": subject, "html": html},
        )

    alert = prepare_monitoring_alert(
        email=user.email, preferences=prefs.model_dump(), ticker=holding.ticker,
        status_before=status_before, persisted_events=persisted_events,
    )
    if alert is None:
        return None
    if alert.event_id is None:
        raise ValueError("A monitoring alert requires a persisted event")
    payload = asdict(alert)
    # The current recipient is resolved at delivery; the event has its own column.
    del payload["to_email"], payload["event_id"]
    return await enqueue_email(
        db, user_id=thesis.user_id, kind="monitoring", key=f"monitoring:{alert.event_id}",
        event_id=alert.event_id, payload=payload,
    )


async def send_queued_monitoring_alert(to_email: str, payload: dict, *, idempotency_key: str) -> bool:
    data = dict(payload)
    if data.get("evidence") is not None:
        data["evidence"] = EvidenceAlert(**data["evidence"])
    alert = MonitoringAlert(to_email=to_email, **data)
    return await send_monitoring_alert(alert, idempotency_key=idempotency_key)


async def send_monitoring_alert(alert: MonitoringAlert, *, idempotency_key: str | None = None) -> bool:
    """Dispatch a prepared alert after the evidence transaction commits."""
    try:
        from app.services.email import send_thesis_break_email, send_thesis_warning_email

        send = send_thesis_break_email if alert.severity == "thesis_breaking" else send_thesis_warning_email
        return await send(
            alert.to_email, alert.ticker, alert.summary,
            evidence=alert.evidence, idempotency_key=idempotency_key,
        )
    except Exception as exc:
        logger.error("Failed to send monitoring alert for %s (%s)", alert.ticker, type(exc).__name__)
        return False


async def maybe_send_thesis_break_alert(*, user, ticker: str, summary: str | None) -> bool:
    """Backward-compatible direct thesis-break sender."""
    if not user:
        return False
    alert = MonitoringAlert(
        to_email=getattr(user, "email", "") or "",
        ticker=_clean(ticker),
        severity="thesis_breaking",
        summary=summary or "A monitoring signal contradicted a core reason for owning this position.",
    )
    if not alert.to_email or (getattr(user, "preferences", None) or {}).get("email_enabled", True) is False:
        return False
    return await send_monitoring_alert(alert)

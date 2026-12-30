"""Tests for the real-time thesis-break alert gating."""
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, patch

import pytest

from app.services import email
from app.services.alerts import (
    enqueue_monitoring_alert,
    maybe_send_thesis_break_alert,
    prepare_monitoring_alert,
    send_monitoring_alert,
    send_queued_monitoring_alert,
)
from app.services.email import send_thesis_warning_email

_EMAIL = "app.services.email.send_thesis_break_email"


def _user(email="u@example.com", email_enabled=True):
    return SimpleNamespace(email=email, preferences={"email_enabled": email_enabled})


async def test_sends_when_enabled_and_cleans_ticker():
    with patch(_EMAIL, new_callable=AsyncMock, return_value=True) as m:
        ok = await maybe_send_thesis_break_alert(user=_user(), ticker="NVDA_US_EQ", summary="Margins compressed.")
    assert ok is True
    m.assert_awaited_once()
    assert m.await_args.args[1] == "NVDA"          # broker suffix stripped
    assert m.await_args.args[2] == "Margins compressed."


async def test_skips_when_email_disabled():
    with patch(_EMAIL, new_callable=AsyncMock) as m:
        ok = await maybe_send_thesis_break_alert(user=_user(email_enabled=False), ticker="X", summary="s")
    assert ok is False
    m.assert_not_awaited()


async def test_skips_when_no_email():
    ok = await maybe_send_thesis_break_alert(
        user=SimpleNamespace(email=None, preferences={}), ticker="X", summary="s"
    )
    assert ok is False


async def test_fallback_summary_when_none():
    with patch(_EMAIL, new_callable=AsyncMock, return_value=True) as m:
        await maybe_send_thesis_break_alert(user=_user(), ticker="X", summary=None)
    assert "contradicted a core reason" in m.await_args.args[2]


async def test_never_raises_on_send_failure():
    with patch(_EMAIL, new_callable=AsyncMock, side_effect=RuntimeError("boom")):
        ok = await maybe_send_thesis_break_alert(user=_user(), ticker="X", summary="s")
    assert ok is False


def _event(*, severity="warning", verdict="threatens"):
    return SimpleNamespace(
        severity=severity,
        verdict=verdict,
        ai_analysis="Revenue growth weakened.",
        evidence_summary=None,
        summary="Revenue update.",
    )


def test_prepares_warning_when_user_wants_warning_alerts():
    alert = prepare_monitoring_alert(
        email="u@example.com",
        preferences={"email_enabled": True, "notification_sensitivity": "all"},
        ticker="NOW_US_EQ",
        status_before="active",
        persisted_events=[_event()],
    )

    assert alert is not None
    assert alert.severity == "warning"
    assert alert.ticker == "NOW"


def test_skips_warning_for_thesis_breaking_only_sensitivity():
    alert = prepare_monitoring_alert(
        email="u@example.com",
        preferences={
            "email_enabled": True,
            "notification_sensitivity": "thesis_breaking_only",
        },
        ticker="NOW",
        status_before="active",
        persisted_events=[_event()],
    )

    assert alert is None


def test_skips_supporting_warning_and_position_already_in_review():
    assert prepare_monitoring_alert(
        email="u@example.com",
        preferences={"email_enabled": True, "notification_sensitivity": "all"},
        ticker="NOW",
        status_before="active",
        persisted_events=[_event(verdict="supports")],
    ) is None
    assert prepare_monitoring_alert(
        email="u@example.com",
        preferences={"email_enabled": True, "notification_sensitivity": "all"},
        ticker="NOW",
        status_before="needs_review",
        persisted_events=[_event(severity="thesis_breaking")],
    ) is None


async def test_dispatches_warning_template():
    alert = prepare_monitoring_alert(
        email="u@example.com",
        preferences={"email_enabled": True, "notification_sensitivity": "all"},
        ticker="NOW",
        status_before="active",
        persisted_events=[_event()],
    )
    assert alert is not None

    with patch(
        "app.services.email.send_thesis_warning_email",
        new_callable=AsyncMock,
        return_value=True,
    ) as send_warning:
        assert await send_monitoring_alert(alert) is True

    send_warning.assert_awaited_once_with(
        "u@example.com",
        "NOW",
        "Revenue growth weakened.",
        evidence=None,
        idempotency_key=None,
    )


async def test_alert_email_links_to_exact_saved_event_with_original_claim_and_source():
    event = _event()
    event.id = uuid4()
    event.source_url = "https://example.com/article?a=1&b=2"
    event.evidence_summary = 'Your thesis: "Revenue keeps growing.\nCustomers keep expanding."\nWhat changed: Reported growth slowed.\nWhy it matters now: Demand may be weaker.'
    alert = prepare_monitoring_alert(email="u@example.com", preferences={}, ticker="NOW_US_EQ", status_before="active", persisted_events=[event])
    assert alert.evidence.claim == "Revenue keeps growing.\nCustomers keep expanding."
    with patch("app.services.email._send_email_via_resend", return_value=True) as sender:
        assert await send_monitoring_alert(alert)
    html = sender.call_args.args[3]
    assert f"/dashboard/positions/NOW_US_EQ?tab=monitoring&amp;event={event.id}" in html
    assert "Revenue keeps growing.<br>Customers keep expanding." in html
    assert "Reported growth slowed." in html
    assert "Revenue growth weakened." in html
    assert "https://example.com/article?a=1&amp;b=2" in html


async def test_email_distinguishes_forecast_from_reported_results():
    from app.services.evidence_alert import EvidenceAlert
    event = _event()
    event.id = uuid4()
    event.evidence_summary = "What changed: Analysts forecast 21% subscription revenue growth."
    event.source_url = "javascript:alert(1)"
    evidence = EvidenceAlert.from_event("NOW", event)
    with patch("app.services.email._send_email_via_resend", return_value=True) as sender:
        await send_thesis_warning_email("u@example.com", "NOW", "Model read", evidence=evidence)
    html = sender.call_args.args[3]
    assert "Analyst forecast (not reported results)" in html
    assert "javascript:" not in html


@pytest.mark.parametrize("severity", ["warning", "thesis_breaking"])
async def test_queued_monitoring_reuses_evidence_and_key_but_not_recipient(severity):
    selected = _event(severity=severity)
    selected.id = uuid4()
    selected.source_url = "https://example.com/results"
    thesis = SimpleNamespace(user=_user(), user_id=uuid4())
    holding = SimpleNamespace(ticker="NOW_US_EQ")
    with patch("app.services.email_outbox.enqueue_email", return_value=uuid4()) as enqueue:
        await enqueue_monitoring_alert(
            None, thesis=thesis, holding=holding, status_before="active",
            persisted_events=[_event(verdict="supports"), selected],
        )
    enqueue.assert_awaited_once()
    queued = enqueue.await_args.kwargs
    assert queued["event_id"] == selected.id and queued["key"] == f"monitoring:{selected.id}"
    payload = queued["payload"]
    assert "to_email" not in payload and payload["severity"] == severity
    with patch("app.services.email._send_email_via_resend", side_effect=[False, True]) as send:
        for accepted in (False, True):
            assert await send_queued_monitoring_alert(
                "updated@example.com", payload, idempotency_key=queued["key"],
            ) is accepted
    assert send.await_args_list[0] == send.await_args_list[1]
    assert send.await_args.kwargs["idempotency_key"] == queued["key"]
    assert send.await_args.args[1] == "updated@example.com"
    assert f"/dashboard/positions/NOW_US_EQ?tab=monitoring&amp;event={selected.id}" in send.await_args.args[3]
    assert selected.source_url in send.await_args.args[3]


@pytest.mark.parametrize("sender", [
    email.send_digest_email, email.send_earnings_alert_email,
    email.send_thesis_warning_email, email.send_thesis_break_email,
])
async def test_idempotency_key_reaches_resend_and_requires_provider_confirmation(sender):
    with (
        patch.object(email.settings, "resend_api_key", "test-only"),
        patch("app.services.email.resend.Emails.send", side_effect=[{}, {"id": "accepted"}]) as provider,
    ):
        for accepted in (False, True):
            assert await sender("u@example.com", "NOW", "Summary", idempotency_key="stable-key") is accepted
    assert provider.call_args_list[0] == provider.call_args_list[1]
    assert provider.call_args.args[1] == {"idempotency_key": "stable-key"}

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest

from app.services.ai_monitor import classify_event
from app.services.coverage import CoveragePassBuilder, public_coverage_payload, successful_sources


@pytest.mark.parametrize("outcome", ["skip", "fallback", "unavailable", "not_configured"])
async def test_check_does_not_mistake_unread_evidence_for_a_skip(outcome, monkeypatch, caplog):
    key = None if outcome == "not_configured" else "test"
    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", key)
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", key)
    run = CoveragePassBuilder(uuid4(), uuid4(), "run", "monitoring_run")
    run.record_source("edgar_8k", candidates_returned=1)
    run.selected_signal_ids = ["sales"]
    skip = '{"severity":"skip","analysis":""}'
    with patch("openai.AsyncOpenAI") as primary, patch("app.services.ai_monitor.anthropic.AsyncAnthropic") as backup:
        primary.return_value.chat.completions.create = AsyncMock(
            side_effect=None if outcome == "skip" else RuntimeError("insufficient_quota private-details"),
            return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=skip))]),
        )
        backup.return_value.messages.create = AsyncMock(
            side_effect=TimeoutError("private-details") if outcome == "unavailable" else None,
            return_value=SimpleNamespace(content=[SimpleNamespace(text=skip)]),
        )
        assert await classify_event("Sales grow", None, None, None, "News", diagnostics=run.classification) is None
    db = Mock()
    await run.persist(db)
    receipt = public_coverage_payload(db.add.call_args.args[0].payload)
    assert receipt["selected_signal_ids"] == ["sales"]
    assert successful_sources(receipt) == 1
    assert receipt["events_persisted"] == 0
    assert receipt["status"] == ("complete" if outcome in ("skip", "fallback") else "partial")
    assert "private-details" not in str(receipt) + caplog.text
    if outcome == "skip":
        assert "classification" not in receipt
    else:
        assert receipt["classification"] == dict(
            fallback=int(outcome == "fallback"), unavailable=int(outcome != "fallback"),
            credits_exhausted=outcome != "not_configured", not_configured=outcome == "not_configured",
        )


def test_legacy_receipt_does_not_disclose_provider_errors():
    payload = {"sources": {"gemini_news": {
        "queried": True, "error": "RESOURCE_EXHAUSTED private-details",
        "details": {"error_quarters": {"Q1": "private-details"}, "debug": "private-details"},
    }}}
    public = public_coverage_payload(payload)
    assert public["sources"]["gemini_news"]["details"]["limit_reached"]
    assert "private-details" not in str(public)
    assert public["status"] == "unavailable"
    assert "private-details" in str(payload)


async def test_gap_history_is_scoped_and_redacted(client, auth_headers, db, test_user):
    from app.models.holding import Holding
    from app.models.monitoring_gap import MonitoringGap
    from app.models.thesis import Thesis

    holding = Holding(user_id=test_user.id, ticker="V", name="Visa", quantity=2, average_cost_basis=10)
    db.add(holding)
    await db.flush()
    thesis = Thesis(user_id=test_user.id, holding_id=holding.id, why_own_it="Payments grow.", source="user")
    db.add(thesis)
    await db.flush()
    for key in (thesis.id, None):
        db.add(MonitoringGap(thesis_id=key, source="edgar", error_message="private diagnostic", run_id="run"))
    await db.commit()
    result = await client.get("/api/monitoring/gaps", headers=auth_headers)
    assert result.status_code == 200
    assert [gap["thesis_id"] for gap in result.json()] == [str(thesis.id)]
    assert "private diagnostic" not in result.text


async def test_monitor_eval_does_not_reward_a_provider_failure(monkeypatch):
    from tests.eval.monitor_runner import evaluate_alert

    monkeypatch.setattr("app.services.ai_monitor.settings.openai_api_key", "")
    monkeypatch.setattr("app.services.ai_monitor.settings.anthropic_api_key", "")
    assert await evaluate_alert({"input": {"ticker": "EX", "why_own_it": "Sales grow", "event_description": "News"}}) is None

from unittest.mock import AsyncMock

import pytest

from app.services.ai_monitor import ClassificationResult
from app.services.reasoning.types import ReasoningResult
from tests.eval import monitor_runner, runner


async def test_score_saved_rating_even_when_the_judge_is_down(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    raw = {"monitorability": "high", "assessment": {}, "claims": []}
    result = ReasoningResult(True, "success", "stub", "stub", "test",
                             dict(raw, reason_type="mixed"), raw, 0.9, 1, None)
    monkeypatch.setattr("app.services.reasoning.gateway.ThesisReasoningGateway.run",
                        AsyncMock(return_value=result))
    monkeypatch.setattr(runner, "_judge_output", AsyncMock(side_effect=TimeoutError))
    rows = await runner.run_eval(case_ids=["growth_nvda_001"])
    assert len(rows) == 1
    row = rows[0]
    assert row["raw_monitorability"] == row["gateway_monitorability"] == "high"
    assert row["actual_monitorability"] == "medium"
    assert row["active_signals"] == 0
    assert row["live_watches"] == [] and row["status"] == "draft"
    assert row["judge_failed"] and not row["monitorability_match"]


async def test_alert_score_checks_the_persisted_verdict_and_review_state(monkeypatch):
    classify = AsyncMock(side_effect=[
        ClassificationResult("thesis_breaking", "Licence lost.", "threatens"),
        ClassificationResult("warning", "Licence renewed.", "supports"),
    ])
    monkeypatch.setattr("app.services.monitoring_pipeline.classify_event", classify)
    case = {"input": {"ticker": "EX", "why_own_it": "Exclusive licence.",
                      "event_description": "The licence changed."}}
    urgent = await monitor_runner.evaluate_alert(case)
    assert urgent["alert"] == "thesis_breaking" and urgent["needs_review"]
    support = await monitor_runner.evaluate_alert(case)
    assert support["verdict"] == "supports" and support["alert"] is None
    assert not support["needs_review"] and classify.await_count == 2


def test_unavailable_and_suppressed_alerts_count_as_misses():
    rows = [
        {"expected_severity": "thesis_breaking", "expected_direction": "threatens"},
        {"expected_severity": "thesis_breaking", "severity_match": True, "needs_review": True},
        {"expected_severity": "info", "alert": "thesis_breaking", "needs_review": True},
    ]
    metrics = monitor_runner.alert_metrics(rows)
    assert metrics["missed_urgent"] == 2 and metrics["false_urgent"] == 1
    assert metrics["direction_accuracy"] == 0
    assert metrics["severity_accuracy"] == 1 / 3


def test_watch_coverage_counts_live_retrieval_not_ratings_or_raw_signals():
    from tests.eval.paired import watch_coverage

    rows = [
        {"ticker": "A", "expected_monitorability": "medium", "rating_error": "unavailable"},
        {"ticker": "B", "expected_monitorability": "medium", "status": "draft", "active_signals": 1},
        {"ticker": "C", "expected_monitorability": "medium", "live_watches": [{"label": "Fleet usage"}]},
    ]
    assert watch_coverage(rows)["medium"] == {"cases": 3, "monitored": 1, "drafts": ["B"]}


async def test_quality_gate_uses_previous_decomposition_before_saving(monkeypatch, tmp_path):
    import json
    from unittest.mock import Mock

    from tests.eval import test_decomposition_evals as gate

    monkeypatch.setattr(gate, "RESULTS_DIR", tmp_path)
    prior = {"results": [{"id": "old", "normalised_10": 9, "decomposition_success": True}]}
    (tmp_path / "ci_20260101_010203.json").write_text(json.dumps(prior))
    (tmp_path / "monitor_ci_20260201_010203.json").write_text('{"results":[]}')
    rows = [{"id": str(i), "normalised_10": 10, "decomposition_success": True,
             "monitorability_match": True} for i in range(5)]
    rows.append({"id": "old", "normalised_10": 0, "decomposition_success": False})
    run = AsyncMock(return_value=rows)
    save = Mock()
    monkeypatch.setattr(gate, "run_eval", run)
    monkeypatch.setattr(gate, "save_results", save)
    with pytest.raises(AssertionError, match="Regression.*"):
        await gate.test_decomposition_prompt_quality()
    run.assert_awaited_once()
    save.assert_not_called()


async def test_missing_judge_credentials_stop_before_paid_calls(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    run = AsyncMock(return_value=None)
    monkeypatch.setattr(runner, "_run_decomposition", run)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        await runner.run_eval(case_ids=["growth_nvda_001"])
    run.assert_not_awaited()

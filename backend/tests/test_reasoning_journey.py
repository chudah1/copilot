"""Exercise the production daily job and SQLite outbox without any providers."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.ai_monitor import ClassificationResult
from app.services.reasoning.types import ReasoningResult
from tests.eval import reasoning_journey as bench


def test_unseen_runs_reject_old_inputs_and_duplicate_stories_before_launch(tmp_path):
    previous, current = tmp_path / "previous.json", tmp_path / "current.json"
    earlier = dict(ticker="EA", name="East Air", event_description="Traffic rose 14%.")
    candidate = dict(ticker="WC", name="West Cargo", event_description="Cargo volumes fell 6%.")
    bench._write(previous, [earlier])
    bench._write(current, [candidate])
    assert sum(bench.check_fresh([candidate], current, [previous, current]).values()) == 1
    with pytest.raises(ValueError, match="No earlier cases"):
        bench.check_fresh([candidate], current, [current])
    for key, value in earlier.items():
        with pytest.raises(ValueError, match=f"Repeated {key}"):
            bench.check_fresh([candidate | {key: " " + value.swapcase()}], current, [previous])
    with pytest.raises(ValueError, match="Repeated event_description"):
        bench.check_fresh([candidate, candidate | dict(ticker="WA", name="West Air")], current, [previous])


def _result():
    signal = dict(signal_type="news_topic", signal_label="Operating licence renewal",
                  confidence=0.95, confirmation_required=False,
                  signal_config_json={"topic": "operating licence"})
    entity = dict(entity_name="Example", entity_ticker="EX", entity_type="held_company",
                  relation_type="validated_by", confidence=0.95, confirmation_required=False,
                  signals=[signal])
    claim = dict(claim_text="The operating licence stays valid.", claim_type="regulatory",
                 confidence=0.92, entities=[entity])
    out = dict(reason_type="business_performance", monitorability="medium",
               decomposition_confidence=0.92, claims=[claim])
    return ReasoningResult(True, "success", "stub", "stub", "test", out, out, 0.9, 1, None)


@pytest.fixture
def gateway(monkeypatch):
    gateway = AsyncMock()
    gateway.run.return_value = _result()
    monkeypatch.setattr(bench.decomposition, "get_reasoning_gateway", lambda: gateway)
    return gateway


@pytest.mark.parametrize("email", [True, False])
async def test_daily_saves_once_and_respects_preferences(monkeypatch, email, gateway):
    monkeypatch.setattr(bench.settings, "openai_api_key", "")
    monkeypatch.setattr(bench.settings, "anthropic_api_key", "")
    classify = AsyncMock(return_value=ClassificationResult("thesis_breaking", "Licence lost.", "threatens"))
    monkeypatch.setattr("app.services.monitoring_pipeline.classify_event", classify)
    delivery = AsyncMock(side_effect=AssertionError("no email in an eval"))
    monkeypatch.setattr("app.services.email_outbox.deliver_email", delivery)
    case = dict(ticker="EX", name="Example", why_own_it="The operating licence stays valid.",
                event_description="Example lost its operating licence after a final ruling.",
                evidence={"article_id": "licence-ruling"} if email else {})
    row = await bench.journey(case, preferences={"email_enabled": email})
    assert row["saved"] == 1 and row["needs_review"] and row["repeat_checked"]
    assert row["reviewed_repeat_checked"]
    assert row["queued"] == int(email)
    assert row["alert"] == ("thesis_breaking" if email else None)
    delivery.assert_not_awaited()


async def test_no_observation_does_not_open_a_review(monkeypatch, gateway):
    classify = AsyncMock(side_effect=AssertionError("No observation to classify"))
    monkeypatch.setattr("app.services.monitoring_pipeline.classify_event", classify)
    case = dict(ticker="EX", name="Example", why_own_it="The operating licence stays valid.")
    row = await bench.journey(case)
    assert row["saved"] == row["queued"] == 0
    assert not row["needs_review"] and not row["reviewed_repeat_checked"]
    classify.assert_not_awaited()


async def test_missing_tape_cannot_look_like_a_skip(tmp_path):
    with pytest.raises(RuntimeError, match="missing chat"):
        with bench.recorded_client({}, tmp_path / "unused.json"):
            # The relevance filter normally catches provider errors and keeps the item.
            await bench.job.filter_candidates_by_thesis_relevance_with_drops(
                [{"description": "Lost its permit.", "event_type": "news_or_earnings_candidate"}],
                signal_descriptors=[{"label": "Permit"}], ticker="EX", why_own_it="Valid permit",
            )


async def test_record_and_replay_rejects_malformed_responses(tmp_path):
    client = SimpleNamespace(chat=SimpleNamespace(completions=AsyncMock()))
    message = SimpleNamespace(content='{"relevant": true}')
    client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message)])
    tape = {}
    path = tmp_path / "responses.json"
    for provider in (client, None):
        with bench.recorded_client(tape, path, provider):
            sdk = bench.openai.AsyncOpenAI()
            result = await sdk.chat.completions.create(messages=[])
            assert result.choices[0].message.content == message.content
    client.chat.completions.create.assert_awaited_once()
    tape[next(iter(tape))] = "invalid"
    with pytest.raises(RuntimeError, match="invalid chat"):
        with bench.recorded_client(tape, path):
            await bench.openai.AsyncOpenAI().chat.completions.create(messages=[])

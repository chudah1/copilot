from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import settings
from app.services import model_usage
from app.services.reasoning.providers import AnthropicReasoningProvider, GeminiReasoningProvider
from app.services.reasoning.simple_cache import TTLCache
from app.services.reasoning.types import ReasoningRequest, ReasoningTaskType


@pytest.fixture
def decomposition(monkeypatch):
    monkeypatch.setattr(model_usage, "_totals", {})
    return ReasoningRequest(
        task_type=ReasoningTaskType.DECOMPOSE_THESIS,
        payload={"ticker": "XYZ", "name": "Example", "why_own_it": "Recurring sales"},
    )


async def test_gemini_timeout_counts_both_attempts_but_not_the_cached_result(monkeypatch, decomposition):
    monkeypatch.setattr(settings, "gemini_api_key", "test")
    sdk = MagicMock()
    monkeypatch.setattr("google.genai.Client", sdk)
    response = SimpleNamespace(text='{"claims": []}', usage_metadata={"prompt_token_count": 9, "candidates_token_count": 3})
    sdk.return_value.aio.models.generate_content = AsyncMock(side_effect=[TimeoutError(), response])
    provider = GeminiReasoningProvider()
    provider._cache = TTLCache(ttl_seconds=60)

    assert (await provider.run(decomposition)).success
    assert (await provider.run(decomposition)).success
    row, = model_usage.usage_summary()
    assert (row["provider"], row["operation"], row["model"]) == ("gemini", "thesis_decomposition", provider.model)
    assert (row["calls"], row["failures"], row["input_tokens"], row["output_tokens"]) == (2, 1, 9, 3)


async def test_anthropic_stream_records_entry_failure_and_final_message_usage(monkeypatch, decomposition):
    monkeypatch.setattr(settings, "anthropic_api_key", "test")
    sdk = MagicMock()
    monkeypatch.setattr("anthropic.AsyncAnthropic", sdk)
    context = sdk.return_value.messages.stream.return_value
    stream = AsyncMock()
    context.__aenter__.side_effect = [TimeoutError(), stream]
    stream.get_final_message.return_value = SimpleNamespace(
        usage=SimpleNamespace(input_tokens=12, output_tokens=8), stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", input={"claims": []})],
    )
    provider = AnthropicReasoningProvider()
    provider._cache = TTLCache(ttl_seconds=60)

    assert not (await provider.run(decomposition)).success
    assert (await provider.run(decomposition)).success
    row, = model_usage.usage_summary()
    assert (row["provider"], row["operation"], row["model"]) == ("anthropic", "thesis_decomposition", provider.model)
    assert (row["calls"], row["failures"], row["input_tokens"], row["output_tokens"]) == (2, 1, 12, 8)

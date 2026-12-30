import asyncio
import json
import logging
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from app.services import model_usage as meter


@pytest.fixture(autouse=True)
def isolated_meter(monkeypatch):
    monkeypatch.setattr(meter, "_totals", {})
    monkeypatch.setattr(meter.settings, "model_costs_json", "")


async def _result(response):
    return response


async def test_chat_and_responses_include_cached_tokens_only_once(monkeypatch, caplog):
    monkeypatch.setattr(meter.settings, "model_costs_json", json.dumps({"test": {
        "input_per_million": 2, "cached_input_per_million": 0.5,
        "output_per_million": 3, "search_per_call": 0.01,
    }}))
    chat = NS(usage=NS(prompt_tokens=100, completion_tokens=30, prompt_tokens_details=NS(cached_tokens=20)))
    response = {
        "usage": {"input_tokens": 50, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 5}},
        "output": [
            {"type": "web_search_call", "action": {"query": "private query"}},
            NS(type="message", content="private message https://example.com"),
            NS(type="web_search_call"),
        ],
    }
    with caplog.at_level(logging.INFO, logger=meter.__name__):
        for value in (chat, response):
            assert await meter.measured_call("openai", "research", "test", _result(value)) is value

    row, = meter.usage_summary()
    assert (row["provider"], row["operation"], row["model"]) == ("openai", "research", "test")
    assert (row["calls"], row["failures"], row["unknown_usage_calls"], row["unpriced_calls"]) == (2, 0, 0, 0)
    assert (row["input_tokens"], row["cached_input_tokens"], row["output_tokens"]) == (150, 25, 40)
    assert row["search_calls"] == 2
    assert row["estimated_cost_usd"] == pytest.approx(0.02 + (125 * 2 + 25 * 0.5 + 40 * 3) / 1e6)
    assert row["latency_ms"] >= 0
    events = [json.loads(r.message) for r in caplog.records if r.name == meter.__name__]
    assert [event["search_calls"] for event in events] == [0, 2]
    assert all(event["event"] == "model_usage" for event in events)
    assert "private" not in caplog.text and "https://" not in caplog.text


async def test_anthropic_counts_separate_cache_reads_writes_and_search_requests(monkeypatch):
    monkeypatch.setattr(meter.settings, "model_costs_json", json.dumps({"test": {
        "input_per_million": 1, "cached_input_per_million": 2, "cache_write_input_per_million": 3,
        "output_per_million": 4, "search_per_call": 0.01,
    }}))
    response = NS(usage=NS(
        input_tokens=30, output_tokens=10, cache_read_input_tokens=20,
        cache_creation_input_tokens=5, server_tool_use=NS(web_search_requests=1),
    ))
    await meter.measured_call("anthropic", "decompose", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["input_tokens"], row["cached_input_tokens"], row["cache_write_input_tokens"]) == (55, 20, 5)
    assert row["estimated_cost_usd"] == pytest.approx(0.01 + (30 + 20 * 2 + 5 * 3 + 10 * 4) / 1e6)


async def test_gemini_includes_thoughts_and_preserves_unknown_price():
    response = NS(usage_metadata=NS(
        prompt_token_count=50, cached_content_token_count=5, candidates_token_count=20, thoughts_token_count=8,
    ))
    await meter.measured_call("gemini", "decompose", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["input_tokens"], row["cached_input_tokens"], row["output_tokens"]) == (50, 5, 28)
    assert (row["unknown_usage_calls"], row["unpriced_calls"], row["estimated_cost_usd"]) == (0, 1, None)


async def test_grounding_queries_are_not_tool_invocation_counts(monkeypatch, caplog):
    monkeypatch.setattr(meter.settings, "model_costs_json", json.dumps({"test": {
        "input_per_million": 1, "output_per_million": 2, "search_per_call": 3,
    }}))
    response = NS(
        usage_metadata=NS(prompt_token_count=7, candidates_token_count=8),
        candidates=[NS(grounding_metadata=NS(web_search_queries=["private news query"]))],
    )
    with caplog.at_level(logging.INFO, logger=meter.__name__):
        await meter.measured_call("gemini", "news_search", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["input_tokens"], row["output_tokens"], row["search_calls"]) == (7, 8, 0)
    assert (row["unknown_usage_calls"], row["unpriced_calls"], row["estimated_cost_usd"]) == (1, 1, None)
    assert "private" not in caplog.text


async def test_embedding_only_needs_input_rate_and_unknown_calls_do_not_erase_cost(monkeypatch):
    monkeypatch.setattr(meter.settings, "model_costs_json", '{"test":{"input_per_million":2}}')
    for response in (NS(usage=NS(prompt_tokens=50)), None, Mock(), NS(usage={})):
        await meter.measured_call("openai", "embeddings", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["input_tokens"], row["output_tokens"], row["calls"], row["failures"]) == (50, 0, 4, 0)
    assert (row["unknown_usage_calls"], row["unpriced_calls"]) == (3, 3)
    assert row["estimated_cost_usd"] == pytest.approx(0.0001)


@pytest.mark.parametrize("config", [
    "not JSON", "[]", '{"other":{"input_per_million":1}}',
    '{"test":{"input_per_million":1,"output_per_million":2}}',  # no search rate
    *[json.dumps({"test": {"input_per_million": 1, "output_per_million": 2, "search_per_call": rate}})
      for rate in (float("nan"), float("inf"), -1, True, "2")],
])
async def test_invalid_or_missing_rates_leave_the_whole_call_unpriced(monkeypatch, config):
    monkeypatch.setattr(meter.settings, "model_costs_json", config)
    response = NS(usage=NS(input_tokens=2, output_tokens=3), output=[NS(type="web_search_call")])
    await meter.measured_call("openai", "research", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["search_calls"], row["unknown_usage_calls"], row["unpriced_calls"]) == (1, 0, 1)
    assert row["estimated_cost_usd"] is None


async def test_missing_usage_still_counts_search_tools_and_partial_counts():
    for usage in (None, NS(input_tokens=2), NS(input_tokens=True, output_tokens=1)):
        response = NS(usage=usage, output=[NS(type="web_search_call")])
        await meter.measured_call("openai", "research", "test", _result(response))
    row, = meter.usage_summary()
    assert (row["search_calls"], row["unknown_usage_calls"], row["unpriced_calls"]) == (3, 3, 3)
    assert (row["input_tokens"], row["output_tokens"]) == (2, 1)


async def test_malformed_metadata_and_logging_errors_do_not_break_the_call(monkeypatch):
    class Blocked:
        @property
        def usage(self):
            raise ValueError("private response")

    response = Blocked()
    monkeypatch.setattr(meter.logger, "info", Mock(side_effect=RuntimeError))
    assert await meter.measured_call("openai", "research", "test", _result(response)) is response
    row, = meter.usage_summary()
    assert (row["unknown_usage_calls"], row["failures"]) == (1, 0)


@pytest.mark.parametrize("error", [RuntimeError("private exception"), asyncio.CancelledError("private cancellation")])
async def test_failures_and_cancellation_propagate_without_logging_details(error, caplog):
    async def fail():
        raise error

    with caplog.at_level(logging.INFO, logger=meter.__name__), pytest.raises(type(error)) as caught:
        await meter.measured_call("openai", "private@example.com", "https://private.com", fail())
    assert caught.value is error
    row, = meter.usage_summary()
    assert (row["calls"], row["failures"], row["unknown_usage_calls"], row["unpriced_calls"]) == (1, 1, 1, 1)
    assert "private" not in caplog.text + str(row)


async def test_group_cardinality_is_bounded_and_snapshots_are_independent(monkeypatch):
    monkeypatch.setattr(meter, "_MAX_GROUPS", 3)
    for operation in ("a", "b", "c", "d", "a"):
        await meter.measured_call("openai", operation, "test", _result(None))
    rows = meter.usage_summary()
    assert {row["operation"]: row["calls"] for row in rows} == {"a": 2, "b": 1, "other": 2}
    rows[0]["calls"] = 111
    assert sum(row["calls"] for row in meter.usage_summary()) == 5

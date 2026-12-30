"""Process-local SDK call counters. Only static operation and model IDs belong here."""

import json
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Awaitable
from contextlib import suppress
from functools import lru_cache
from threading import Lock
from typing import TypeVar

from app.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T")
_MAX_GROUPS = 128
_OVERFLOW = ("other", "other", "other")
_totals: dict[tuple[str, str, str], Counter] = {}
_lock = Lock()


def _label(value: str) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,96}", value, re.ASCII) else "unknown"


def _get(obj, field):
    return obj.get(field) if isinstance(obj, dict) else getattr(obj, field, None)


def _count(obj, field) -> int | None:
    value = _get(obj, field)
    return value if type(value) is int and value >= 0 else None


def _usage(provider: str, operation: str, response) -> Counter:
    usage = _get(response, "usage")
    inputs = _count(usage, "input_tokens")
    outputs = _count(usage, "output_tokens")
    cached = writes = searches = 0
    search_unknown = False
    if provider == "anthropic":
        # Unlike OpenAI, Anthropic reports both cache categories outside input_tokens.
        cached = _count(usage, "cache_read_input_tokens") or 0
        writes = _count(usage, "cache_creation_input_tokens") or 0
        if inputs is not None:
            inputs += cached + writes
        searches = _count(_get(usage, "server_tool_use"), "web_search_requests") or 0
    elif provider == "gemini":
        usage = _get(response, "usage_metadata")
        inputs = _count(usage, "prompt_token_count")
        outputs = _count(usage, "candidates_token_count")
        if outputs is not None:
            outputs += _count(usage, "thoughts_token_count") or 0
        cached = _count(usage, "cached_content_token_count") or 0
        # Grounding queries and sources aren't a count of billable tool calls.
        search_unknown = operation == "news_search"
    elif provider == "openai":
        details = _get(usage, "input_tokens_details")
        if inputs is None and outputs is None:
            inputs = _count(usage, "prompt_tokens")
            outputs = _count(usage, "completion_tokens")
            details = _get(usage, "prompt_tokens_details")
        if operation == "embeddings":
            outputs = 0
        cached = _count(details, "cached_tokens") or 0
        items = _get(response, "output")
        if isinstance(items, (list, tuple)):
            searches = sum(_get(item, "type") == "web_search_call" for item in items)
        elif operation == "research_search":
            search_unknown = True

    return Counter(
        unknown_usage_calls=int(search_unknown or inputs is None or outputs is None or inputs < cached + writes),
        input_tokens=inputs or 0, output_tokens=outputs or 0, cached_input_tokens=cached,
        cache_write_input_tokens=writes, search_calls=searches,
    )


@lru_cache(maxsize=1)
def _prices(config: str) -> dict:
    try:
        prices = json.loads(config, parse_int=float)
    except (ValueError, RecursionError):
        return {}
    return prices if isinstance(prices, dict) else {}


def _estimate(model: str, usage: Counter) -> float | None:
    rates = _prices(settings.model_costs_json).get(model)
    if usage["unknown_usage_calls"] or not isinstance(rates, dict):
        return None
    cached = usage["cached_input_tokens"]
    writes = usage["cache_write_input_tokens"]
    units = {
        "input_per_million": (usage["input_tokens"] - cached - writes) / 1_000_000,
        "cached_input_per_million": cached / 1_000_000,
        "cache_write_input_per_million": writes / 1_000_000,
        "output_per_million": usage["output_tokens"] / 1_000_000,
        "search_per_call": usage["search_calls"],
    }
    cost = 0.0
    for name, quantity in units.items():
        if quantity:
            rate = rates.get(name)
            if type(rate) is not float or not math.isfinite(rate) or rate < 0:
                return None
            cost += quantity * rate
    return cost if math.isfinite(cost) else None


def _row(key, totals):
    provider, operation, model = key
    row = dict(provider=provider, operation=operation, model=model, **totals)
    if totals["unpriced_calls"] == totals["calls"]:
        row["estimated_cost_usd"] = None
    return row


def _record(provider, operation, model, response, failed, latency_ms):
    key = (_label(provider), _label(operation), _label(model))
    try:
        counts = _usage(provider, operation, response)
    except Exception:
        # SDK properties can raise when a response was blocked or incomplete.
        counts = _usage(provider, operation, None)
    cost = _estimate(model, counts)
    counts.update(
        calls=1, failures=int(failed), latency_ms=latency_ms,
        unpriced_calls=int(cost is None), estimated_cost_usd=cost or 0.0,
    )
    with _lock:
        if key not in _totals and len(_totals) >= _MAX_GROUPS - 1:
            key = _OVERFLOW
        _totals.setdefault(key, Counter()).update(counts)
    logger.info(json.dumps({"event": "model_usage", **_row(key, counts)}))


async def measured_call(provider: str, operation: str, model: str, call: Awaitable[T]) -> T:
    """Observe one SDK await, preserving its return value, exception or cancellation."""
    started = time.perf_counter()
    response = None
    failed = True
    try:
        response = await call
        failed = False
        return response
    finally:
        # Telemetry must never mask a provider error or disrupt a successful call.
        with suppress(Exception):
            _record(provider, operation, model, response, failed, (time.perf_counter() - started) * 1000)


def usage_summary() -> list[dict]:
    """Cumulative since process start; cost and latency are sums, cost only for priced calls."""
    with _lock:
        return [_row(key, totals) for key, totals in sorted(_totals.items())]

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.services import macro_data


NOW = datetime(2026, 12, 25, tzinfo=UTC)


@pytest.fixture
def get(monkeypatch):
    monkeypatch.setattr(macro_data, "_cache", {})
    mock = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "get", mock)
    return mock


def csv_response(series, rows):
    return httpx.Response(
        200, text=f"observation_date,{series}\n{rows}",
        request=httpx.Request("GET", "https://fred.stlouisfed.org/graph/fredgraph.csv"),
    )


@pytest.mark.parametrize("series", ["DCOILWTICO", "DCOILBRENTEU"])
async def test_spot_compares_latest_published_prices_and_shares_fetch(get, series):
    get.return_value = csv_response(
        series, "2026-12-18,71.00\n2026-12-19,.\n2026-12-21,73.20\n2026-12-22,\n",
    )
    first, second = await asyncio.gather(*(
        macro_data.get_observation(series, now=NOW) for _ in range(2)
    ))
    assert first == second == macro_data.Observation(
        date(2026, 12, 21), 73.2, date(2026, 12, 18), 71.0,
        f"https://fred.stlouisfed.org/series/{series}",
        history=((date(2026, 12, 18), 71.0), (date(2026, 12, 21), 73.2)),
    )
    get.assert_awaited_once()
    assert get.call_args.kwargs["params"]["id"] == series


@pytest.mark.parametrize("series", ["DCOILWTICO", "DCOILBRENTEU", "DFII10"])
async def test_retains_batch_in_order_for_14_days_ending_at_latest_observation(get, series):
    get.return_value = csv_response(
        series,
        "2026-12-08,82\n2026-12-09,81\n2026-12-22,76\n2026-12-21,77\n"
        "2026-12-20,.\n2026-12-18,78\n2026-12-23,",
    )
    point = await macro_data.get_observation(series, now=NOW)
    assert point.history == (
        (date(2026, 12, 9), 81), (date(2026, 12, 18), 78),
        (date(2026, 12, 21), 77), (date(2026, 12, 22), 76),
    )


async def test_real_yields_are_rates_that_can_be_negative(get):
    get.return_value = csv_response("DFII10", "2026-12-22,-0.15\n2026-12-23,0.00")
    point = await macro_data.get_observation("DFII10", now=NOW)
    assert point.value == 0
    assert point.previous_value == -0.15


async def test_core_pce_uses_each_months_own_year_ago_index(get):
    get.return_value = csv_response(
        "PCEPILFE", "2025-10-01,100\n2025-11-01,102\n2026-10-01,102\n2026-11-01,105.06",
    )
    point = await macro_data.get_observation("PCEPILFE", now=NOW)
    assert point.value == 3
    assert point.previous_value == 2
    assert point.history == ()
    assert point.date == date(2026, 11, 1)


@pytest.mark.parametrize("series, rows", [
    ("DCOILWTICO", "2026-12-22,10\n2026-12-26,20"),  # future
    ("DCOILWTICO", "2026-11-20,70\n2026-11-21,71"),  # stale
    ("DCOILWTICO", "2026-11-20,70\n2026-12-21,71"),  # not a daily comparison
    ("DCOILWTICO", "2026-12-21,70\n2026-12-22,nan"),
    ("DCOILWTICO", "2026-12-21,inf\n2026-12-22,71"),
    ("DCOILWTICO", "2026-12-21,70\n2026-12-21,71"),
    ("DCOILWTICO", "2026-12-21,70\n2026-12-22,0"),
    ("DCOILWTICO", "2026-12-22,75"),
    ("PCEPILFE", "2025-11-01,102\n2026-10-01,104\n2026-11-01,106"),
    ("PCEPILFE", "2025-09-01,100\n2025-11-01,102\n2026-09-01,104\n2026-11-01,106"),
])
async def test_unusable_observations_do_not_generate_evidence(get, series, rows):
    get.return_value = csv_response(series, rows)
    assert await macro_data.get_observation(series, now=NOW) is None


async def test_rejects_unknown_identifier_before_network_request(get):
    assert await macro_data.get_observation("DCOILWTICO&fq=Annual", now=NOW) is None
    get.assert_not_awaited()


async def test_bad_response_does_not_create_or_extend_a_successful_receipt(get):
    get.side_effect = [
        httpx.ReadTimeout("timeout"),
        csv_response("DFII10", "2026-12-22,1.5\n2026-12-23,1.6"),
        csv_response("DCOILWTICO", "2026-12-22,70\n2026-12-23,72"),
        csv_response("DCOILWTICO", "2026-12-22,70\n2026-12-23,72"),
    ]
    assert await macro_data.get_observation("DCOILWTICO", now=NOW) is None
    assert await macro_data.get_observation("DCOILWTICO", now=NOW) is None
    assert (await macro_data.get_observation("DCOILWTICO", now=NOW)).value == 72
    assert await macro_data.get_observation("DCOILWTICO", now=NOW + timedelta(days=30)) is None


async def test_expired_result_is_not_reused_when_refresh_fails(get, monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(macro_data, "time", clock)
    get.side_effect = [
        csv_response("DFII10", "2026-12-22,2.3\n2026-12-23,2.25"),
        httpx.ReadTimeout("timeout"),
    ]
    first = await macro_data.get_observation("DFII10", now=NOW)
    assert first.value == 2.25
    clock.monotonic = lambda: 150
    assert await macro_data.get_observation("DFII10", now=NOW) == first
    get.assert_awaited_once()
    clock.monotonic = lambda: 3701
    assert await macro_data.get_observation("DFII10", now=NOW) is None
    assert get.await_count == 2

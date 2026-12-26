"""Read published EIA, Treasury and BEA observations via FRED, not live quotes."""

from __future__ import annotations

import asyncio
import csv
import math
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx


@dataclass(frozen=True)
class Observation:
    date: date
    value: float
    previous_date: date
    previous_value: float
    source_url: str
    history: tuple[tuple[date, float], ...] = ()


# EIA publishes daily spot observations in batches. Core PCE dates are the
# first of the reference month, usually published near the end of the next.
_MAX_AGE_DAYS = {"DCOILWTICO": 10, "DCOILBRENTEU": 10, "DFII10": 7, "PCEPILFE": 95}
_cache: dict[str, tuple[date, float, Observation]] = {}
_pending: dict[tuple[str, date], asyncio.Task[Observation | None]] = {}


def _parse(series_id: str, body: str, today: date) -> Observation | None:
    rows = csv.reader(body.splitlines(), strict=True)
    if next(rows, []) != ["observation_date", series_id]:
        return None
    points: dict[date, float] = {}
    for stamp, raw in rows:
        if raw in ("", "."):  # weekends, holidays and unpublished observations
            continue
        day = date.fromisoformat(stamp)
        value = float(raw)
        if day > today or day in points or not math.isfinite(value):
            return None
        if series_id != "DFII10" and value <= 0:
            return None
        points[day] = value
    if len(points) < 2:
        return None
    dates = sorted(points)
    previous, current = dates[-2:]
    if (today - current).days > _MAX_AGE_DAYS[series_id]:
        return None
    history = ()
    if series_id == "PCEPILFE":
        # Compare two adjacent months' YoY inflation, not the raw price index.
        if previous.day != 1 or current.day != 1 or (current - previous).days > 31:
            return None
        for day in (previous, current):
            base = points.get(day.replace(year=day.year - 1))
            if base is None:
                return None
            points[day] = round(100 * (points[day] / base - 1), 6)
            if not math.isfinite(points[day]):
                return None
    elif (current - previous).days > 7:
        return None
    else:
        # Preserve earlier crossings when several trading days arrive together.
        history = tuple((day, points[day]) for day in dates if (current - day).days < 14)
    return Observation(
        current, points[current], previous, points[previous],
        f"https://fred.stlouisfed.org/series/{series_id}", history=history,
    )


async def _fetch(series_id: str, today: date) -> Observation | None:
    start = today - timedelta(days=520 if series_id == "PCEPILFE" else 30)
    try:
        async with asyncio.timeout(12), httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": series_id, "cosd": start.isoformat()},
            )
            response.raise_for_status()
            point = _parse(series_id, response.text, today)
    except (TimeoutError, httpx.HTTPError, csv.Error, ValueError):
        return None
    if point is not None:
        _cache[series_id] = (today, time.monotonic() + 3600, point)
    return point


async def get_observation(series_id: str, *, now: datetime) -> Observation | None:
    """Share one request per series across concurrent holders, never their cases."""
    if series_id not in _MAX_AGE_DAYS:
        return None
    today = now.astimezone(UTC).date() if now.tzinfo else now.date()
    cached = _cache.get(series_id)
    if cached and cached[0] == today and cached[1] > time.monotonic():
        return cached[2]
    key = (series_id, today)
    if key not in _pending:
        task = asyncio.create_task(_fetch(series_id, today))
        _pending[key] = task
        task.add_done_callback(lambda _: _pending.pop(key, None))
    return await asyncio.shield(_pending[key])

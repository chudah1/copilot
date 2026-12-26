"""Check confirmed external drivers separately from the holding's own quote."""
from __future__ import annotations

import asyncio
import math
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.services import macro_data
from app.services.coverage import CoveragePassBuilder, latest_coverage_passes
from app.services.macro_series import SERIES, is_macro_signal, series_for_signal
from app.services.monitoring import OPERATORS


def _number(raw: str | None) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _worth_review(signal: dict, series: str, point: macro_data.Observation) -> bool:
    # This selects evidence, not an alert. A single move doesn't prove a
    # sustained trend or tell us which direction matters to this investor.
    is_oil = SERIES[series][1] == "USD/barrel"
    threshold = _number(signal.get("threshold"))
    pct = _number(signal.get("threshold_pct"))
    compare = OPERATORS.get(signal.get("operator"))
    if not is_oil and threshold is None:
        threshold = pct
    if compare and threshold is not None:
        return compare(point.value, threshold) != compare(point.previous_value, threshold)
    delta = abs(point.value - point.previous_value)
    if is_oil:
        return round(100 * delta / point.previous_value, 8) >= (pct if pct and pct > 0 else 5.0)
    # Ten basis points between Treasury readings, or a new monthly inflation print.
    return series == "PCEPILFE" or round(delta, 6) >= 0.10


async def _last_readings(session_factory: async_sessionmaker, coverage: CoveragePassBuilder) -> dict:
    # A failed check must not reset the baseline. Only look at this thesis's
    # recent live checks, and release the connection before any provider I/O.
    async with session_factory() as db:
        passes = await latest_coverage_passes(db, coverage.thesis_id, limit=16, live_only=True)
    last = {}
    for receipt in passes:
        if receipt.payload.get("error"):
            continue
        source = receipt.payload.get("sources", {}).get("macro_data", {})
        for sid, check in source.get("details", {}).get("signals", {}).items():
            if check.get("status") == "checked":
                last.setdefault((sid, check.get("series_id")), check.get("as_of"))
    return last


def _review_window(signal: dict, series: str, point: macro_data.Observation, last: dict) -> list[tuple[date, float]]:
    # Some releases contain several trading days. Include intermediate moves
    # and any recovery, rather than reporting a crossing as today's price.
    prior = last.get((signal["signal_id"], series))
    start = next((i for i, (day, _) in enumerate(point.history) if day.isoformat() == prior), None)
    if start is not None and start < len(point.history) - 2:
        window = list(point.history[start:])
        for (day, value), (next_day, next_value) in zip(window, window[1:]):
            change = macro_data.Observation(next_day, next_value, day, value, point.source_url)
            if _worth_review(signal, series, change):
                return window
        day, value = window[0]
        net = macro_data.Observation(point.date, point.value, day, value, point.source_url)
        if _worth_review(signal, series, net):
            return window
    if _worth_review(signal, series, point):
        return [(point.previous_date, point.previous_value), (point.date, point.value)]
    return []


def _candidate(series: str, point: macro_data.Observation, signals: list[dict], window: list[tuple[date, float]]) -> dict:
    label, unit = SERIES[series]

    def reading(value: float) -> str:
        return f"${value:.2f} per barrel" if unit == "USD/barrel" else f"{value:.2f}%"

    fmt = "%b %Y" if series == "PCEPILFE" else "%d %b %Y"
    description = (
        f"{label} was {reading(point.value)} ({point.date.strftime(fmt)}), "
        f"compared with {reading(window[0][1])} ({window[0][0].strftime(fmt)})."
    )
    if len(window) > 2:
        description += " In between: " + ", ".join(
            f"{reading(value)} on {day.strftime(fmt)}" for day, value in window[1:-1]
        ) + "."
    return {
        "event_type": "macro_series_change",
        "description": description,
        "evidence": {
            "provider": "fred", "source": "fred", "url": point.source_url, "series_id": series, "series_label": label,
            "observation_date": point.date.isoformat(), "previous_date": window[0][0].isoformat(),
            "actual_value": point.value, "previous_value": window[0][1], "unit": unit,
            "signal_id": signals[0]["signal_id"], "claim_id": signals[0]["claim_id"],
            "matched_signal_ids": [s["signal_id"] for s in signals],
            "matched_signal_labels": [s["label"] for s in signals],
        },
    }


async def collect_macro_evidence(
    signals: list[dict[str, str]], *, coverage: CoveragePassBuilder, now: datetime,
    session_factory: async_sessionmaker | None = None,
) -> list[dict]:
    checks: dict[str, dict] = {}
    grouped = defaultdict(list)
    for signal in signals:
        if not is_macro_signal(signal):
            continue
        series = series_for_signal(signal)
        if series:
            grouped[series].append(signal)
        else:
            checks[signal["signal_id"]] = {"status": "unsupported", "label": signal["label"]}
    if not checks and not grouped:
        return []

    last = await _last_readings(session_factory, coverage) if session_factory and grouped.keys() - {"PCEPILFE"} else {}
    observations = await asyncio.gather(
        *(macro_data.get_observation(series, now=now) for series in grouped), return_exceptions=True,
    )
    candidates = []
    checked = 0
    for (series, watches), point in zip(grouped.items(), observations):
        label, unit = SERIES[series]
        result = {"status": "unavailable", "label": label, "series_id": series}
        if isinstance(point, macro_data.Observation):
            result.update(status="checked", as_of=point.date.isoformat(), value=round(point.value, 4), unit=unit)
            checked += len(watches)
            windows = [(s, _review_window(s, series, point, last)) for s in watches]
            relevant = [s for s, window in windows if window]
            if relevant:
                window = max((window for _, window in windows), key=len)
                candidates.append(_candidate(series, point, relevant, window))
        for watch in watches:
            checks[watch["signal_id"]] = result

    status = "complete" if checked == len(checks) else "partial" if checked else "unavailable"
    coverage.record_source(
        "macro_data", queried=bool(grouped), candidates_returned=len(candidates),
        details={"status": status, "signals": checks},
        error="Some economic indicators could not be checked." if checked < len(checks) else None,
    )
    return candidates

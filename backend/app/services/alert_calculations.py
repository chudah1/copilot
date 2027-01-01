"""Derive one comparison from grounded operands. No model-provided arithmetic."""
from dataclasses import replace
from decimal import Decimal
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.alert_measurements import Extracted, Observation


def _same_series(data: "Extracted") -> bool:
    metrics = {" ".join(r.metric.casefold().split()) for r in data.test.readings if r.metric}
    return len(metrics) == 1 and len({r.unit for r in data.observations}) == 1


def ordered_pair(data: "Extracted") -> tuple["Observation", "Observation"] | None:
    if len(data.observations) != 2 or not _same_series(data):
        return None
    a, b = data.observations
    if a.period is not None and b.period is not None:
        if abs(a.period - b.period) != 1:
            return None
        return (a, b) if a.period > b.period else (b, a)
    prior = [bool(re.search(r"\b(?:previous|prior|last) (?:year|quarter|month)\b|"
                            r"\b(?:a|one) (?:year|quarter|month) (?:earlier|ago)\b", o.clause))
             for o in (a, b)]
    if sum(prior) == 1:
        return (b, a) if prior[0] else (a, b)
    return None


def _ratio(data: "Extracted", condition: str) -> Decimal | None:
    if len(data.observations) != 2 or data.unit not in {"%", "number"}:
        return None
    a, b = data.observations
    if _different_dates(a, b) or a.unit != b.unit or a.period != b.period or (a.period is None and
            (not data.test.readings[0].period or data.test.readings[0].period != data.test.readings[1].period)):
        return None
    names = [r.metric.casefold().strip() for r in data.test.readings]
    if not all(names) or names[0] == names[1]:
        return None
    # Anchor both operands to the written expression, not the order of the response.
    for i, (top, bottom) in enumerate(((a, b), (b, a))):
        expression = (r"\b" + re.escape(names[i]) +
                      r"\s*(?:as a (?:share|percentage) of|divided by|to|/|over|per)\s*" +
                      re.escape(names[1-i]) + r"\b")
        if re.search(expression, condition) and bottom.value > 0:
            return top.value * (100 if data.unit == "%" else 1) / bottom.value
    return None


def _total(data: "Extracted", condition: str) -> Decimal | None:
    if not _same_series(data) or data.unit != data.observations[0].unit or data.unit in {"%", "points"}:
        return None
    if re.search(r"\b(?:rate|ratio|margin|balance|stock|average|period.end|year.end)\b", condition):
        return None
    if any(re.search(r"\b(?:cumulative|year.to.date|ytd|running total)\b", o.clause)
           for o in data.observations):
        return None
    if re.search(r"\b(?:half[ -]year|(?:first|second|calendar|fiscal) half|six months)\b", condition):
        window = 2
    elif re.search(r"\b(?:annual|full[ -]year|calendar year|fiscal year)\b", condition):
        window = 4
    else:
        return None
    periods = {o.period for o in data.observations}
    if None in periods or len(periods) != window or len(data.observations) != window:
        return None
    start = min(periods)
    if (start - 1) % window or max(periods) != start + window - 1:
        return None
    if re.search(r"\bfirst (?:calendar |fiscal )?half\b", condition) and (start - 1) % 4 != 0:
        return None
    if re.search(r"\bsecond (?:calendar |fiscal )?half\b", condition) and (start - 1) % 4 != 2:
        return None
    return sum(o.value for o in data.observations)


_ORIGINAL = re.compile(r"\b(?:original|initial|underwriting|at inception|at origination)\b")
_REVISION = re.compile(r"\b(?:revised|updated|latest|reforecast|reset|amended)\b")
_PLAN = re.compile(r"\b(?:plan|budget|forecast|estimate|guidance|projection|underwriting)\b")


def _different_dates(a: "Observation", b: "Observation") -> bool:
    for pattern in (r"\b(?:19|20)\d{2}\b", r"\bq[1-4]\b"):
        left, right = (set(re.findall(pattern, o.clause)) for o in (a, b))
        if left and right and left.isdisjoint(right):
            return True
    return False


def _months(text: str) -> int | None:
    match = re.search(r"\b(\d+|one|two|three|four|six|twelve)[ -](month|quarter|year)s?\b", text)
    if match:
        counts = {"one": 1, "two": 2, "three": 3, "four": 4, "six": 6, "twelve": 12}
        n = int(match[1]) if match[1].isdigit() else counts[match[1]]
        return n * {"month": 1, "quarter": 3, "year": 12}[match[2]]
    if match := re.search(r"\bmonth (\d+)\b", text):
        return int(match[1])
    if re.search(r"\b(?:annual|full[ -]year|fiscal year)\b", text):
        return 12
    if re.search(r"\b(?:quarter|quarterly|q[1-4])\b", text):
        return 3
    return None


def _benchmark(data: "Extracted", condition: str) -> tuple["Observation", "Observation"] | None:
    reported = [o for o in data.observations if o.actual]
    forecasts = [o for r, o in zip(data.test.readings, data.observations)
                 if r.status == "forecast" or (r.status == "other" and _ORIGINAL.search(o.clause))]
    if len(reported) != 1 or len(forecasts) != 1 or len(data.observations) != 2:
        return None
    current, baseline = reported[0], forecasts[0]
    if (current.unit != baseline.unit or baseline.value <= 0 or not _PLAN.search(condition)
            or not _PLAN.search(baseline.clause)):
        return None
    if (_ORIGINAL.search(condition) and not _ORIGINAL.search(baseline.clause)
            or bool(_REVISION.search(condition)) != bool(_REVISION.search(baseline.clause))):
        return None
    if _different_dates(current, baseline) or (current.period and baseline.period and current.period != baseline.period):
        return None
    horizon = _months(condition)
    if horizon and (_months(current.clause) != horizon or _months(baseline.clause) not in (None, horizon)):
        return None
    subject = re.search(r"\b(?:original|initial|revised|updated) ([a-z -]+?) "
                        r"(?:forecast|budget|projection|estimate|plan)\b", baseline.clause)
    if subject and not any(term in current.clause and term in condition for term in subject[1].split()):
        return None
    after = re.search(r"\d(?: (?:million|billion|thousand))? (?:of|in|for) ([a-z]+)", baseline.clause)
    if after and after[1] not in current.clause and after[1] not in condition:
        return None
    return current, baseline


def derive(data: "Extracted", condition: str) -> "Extracted | None":
    test = data.test
    if test.count != 1 or data.limit is None:
        return None
    if test.calculation != "benchmark" and not all(o.actual for o in data.observations):
        return None
    value = None
    current = data.observations[0]
    if test.calculation in {"change", "sum"}:
        names = {word.rstrip("s") for word in re.findall(r"[a-z]+", test.metric.lower())}
        if not any(word.rstrip("s") in names for r in test.readings for word in re.findall(r"[a-z]+", r.metric.lower())):
            return None
    if test.calculation in {"change", "benchmark"}:
        pair = _benchmark(data, condition) if test.calculation == "benchmark" else ordered_pair(data)
        if not pair or test.kind == "level":
            return None
        current, prior = pair
        if data.unit == "points" and current.unit == "%":
            value = current.value - prior.value
        elif data.unit == "%" and prior.value > 0:
            value = (current.value - prior.value) * 100 / prior.value
        if value is not None and test.kind == "decrease":
            value = -value
    elif test.calculation == "ratio" and test.kind == "level":
        value = _ratio(data, condition)
    elif test.calculation == "sum" and test.kind == "level":
        value = _total(data, condition)
        current = replace(current, clause=" ".join(o.clause for o in data.observations), period=None)
    if value is None:
        return None
    return replace(data, observations=(replace(current, value=value, unit=data.unit),), calculated=True)

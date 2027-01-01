"""Model-selected measurement spans. Values, scales and dates come from the cited text."""
from calendar import month_name
from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict
from app.services.calculation_engine import Plan

from app.services.condition_verification import (
    _BEFORE, _CONSEQUENCE, _MONTH, _QUANTITY, _SCALE, _UNCONFIRMED, _YEAR, _quarter_number, _terms, _value,
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Reading(_Strict):
    fact_id: str
    metric: str
    quantity: str
    period: str
    status: Literal["actual", "forecast", "other"]


class Measurement(_Strict):
    condition_id: str
    metric: str
    threshold: str
    operator: Literal["<", "<=", ">", ">=", "=="]
    kind: Literal["level", "increase", "decrease"]
    cadence: Literal["month", "quarter", "year", "other"]
    count: int
    calculation: Literal["direct", "change", "ratio", "sum", "benchmark"]
    readings: list[Reading]


class Classification(_Strict):
    scope: Literal["direct", "competitive_move", "peer_results", "industry_proxy", "unrelated"]
    stage: Literal["completed", "precursor", "pending", "incomplete", "indirect", "none"]
    basis: Literal["unrelated", "context", "pressure", "breach"]
    direction: Literal["supports", "threatens", "neutral"]
    trigger: Literal["decisive", "target", "review"]
    condition_ids: list[str]
    observation_ids: list[str]
    measurement: Measurement | None
    plan: Plan | None
    analysis: str


CLASSIFICATION_SCHEMA = Classification.model_json_schema()


@dataclass(frozen=True)
class Observation:
    value: Decimal
    unit: str
    period: int | None
    actual: bool
    clause: str


@dataclass(frozen=True)
class Extracted:
    test: Measurement
    limit: Decimal | None
    unit: str
    observations: tuple[Observation, ...]
    calculated: bool = False


def _span(quote: str, source: str) -> bool:
    return bool(quote.strip() and re.search(r"(?<!\w)" + re.escape(quote.strip()) + r"(?!\w)", source, re.I))


def _metric_span(test: Measurement, condition: str) -> bool:
    # A threshold can interrupt a noun phrase. Remove only the cited
    # comparison and number, not arbitrary intervening nouns or qualifiers.
    before, found, after = condition.lower().partition(test.threshold.lower())
    if not found or not _QUANTITY.search(found):
        return False
    return _span(test.metric, " ".join((_BEFORE.sub("", before) + " " + after).split()))


_TABLE_UNITS = re.compile(
    r"\bin (thousand|million|billion)s of (dollars|pounds|euros)\b", re.I,
)
_CURRENCY = {"dollars": "$", "pounds": "£", "euros": "€"}
_SI_PREFIX = {"": 1, "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12}
_ROW_DATE = re.compile(
    rf"(?:\bq[1-4]\b|(?:quarter (?:ended|ending) )?{_MONTH.pattern}(?: \d{{1,2}}\b)?(?: quarter)?)"
    rf"(?:,?\s+{_YEAR.pattern})?", re.I,
)


def _series_matches(name: str, condition: str) -> bool:
    # Preserve scope. Normalisation is for comparison only, never the receipt.
    def canonical(value):
        return re.sub(r"\boperating activities\b", "operations", value.lower())

    body = _CONSEQUENCE.split(canonical(condition), maxsplit=1)[0]
    metric = canonical(name)
    context = {"exit", "sell", "latest", "recent", "most", "combined", "total", "sum", "rolling", "trailing"}
    return _span(metric, body) and _terms(body) - context <= _terms(metric)


def _series_metric(source: str, test: Measurement, conditions: dict[str, str]) -> str:
    """A date is a row label, not a metric. Recover only a named, cited series."""
    heading, _, body = source.partition(":")
    if len(source) > 4000 or not _ROW_DATE.match(body.strip()):
        raise ValueError("Expected a dated table")
    heading = _TABLE_UNITS.sub("", heading).strip(" ,()")
    label = re.split(r"\b(?:lists?|listed|reports?|reported|shows?|showed|presents?|presented)\s+",
                     heading, flags=re.I)[-1].strip()
    name = re.sub(r"^(?:standalone |individual )?(?:quarterly )?", "", label, flags=re.I)
    if not _terms(name) or re.search(r"[,;/&]|\b(?:and|or|vs|versus|cumulative|ytd|year.to.date)\b", name, re.I):
        raise ValueError("Ambiguous series")
    condition = conditions[test.condition_id]
    if not _series_matches(name, condition):
        definitions = [v for k, v in conditions.items() if k.startswith("must")]
        if (len(definitions) != 1 or not re.search(r"\b(?:that|this|same)\b", condition, re.I)
                or not _series_matches(name, definitions[0])):
            raise ValueError("Uncited series")
    return label


def _dated_rows(source: str, metrics: set[str]) -> dict[int, tuple[str, str]] | None:
    """Bind one shared metric/scale to date-first rows. Never inherit a second series."""
    heading, sep, body = source.partition(":")
    body = body.strip().removesuffix(".")
    if not sep or not _ROW_DATE.match(body):
        return None
    if len(source) > 4000:
        raise ValueError("Ambiguous table")
    rows = re.split(r"[;,]\s*(?:and\s+)?(?=" + _ROW_DATE.pattern + r")", body, flags=re.I)
    if len(rows) < 2:
        return None
    if len(metrics) != 1:
        raise ValueError("Ambiguous table heading")
    metric = next(iter(metrics))
    tail = heading.lower().rpartition(metric)[-1]
    if (not _span(metric, heading) or _TABLE_UNITS.sub("", tail).strip(" ,()")
            or _UNCONFIRMED.search(heading.lower())):
        raise ValueError("Unconfirmed table heading")
    result = {}
    units = set()
    for row in rows:
        date = _ROW_DATE.match(row)
        period = _period(date[0], "quarter")
        day = re.search(r"(" + _MONTH.pattern + r") (\d{1,2})\b", date[0].lower())
        if day and _period(day[0], "quarter") is None:
            raise ValueError("Expected a quarter end")
        value = re.sub(r"^\s*[,=:]?\s*", "", row[date.end():]).strip()
        # No additional words: a second metric, forecast or unit change is not
        # part of a single series. A naked year or month is not a quarter.
        match = _QUANTITY.fullmatch(value.lower())
        if (period is None or period in result or not match
                or (_TABLE_UNITS.search(heading) and (match["unit"] or match["currency"]))):
            raise ValueError("Ambiguous dated series")
        units.add(_value(match)[1])
        result[period] = (heading + ": " + row, value)
    if len(units) > 1 or min(result) <= 4 < max(result):
        raise ValueError("Mixed units or missing years in dated series")
    return result


def _unit_symbol(text: str) -> str:
    """SI prefix case matters. Do not infer a currency exchange rate."""
    token = _QUANTITY.search(text.lower())
    suffix = text[token.end():] if token else ""
    symbol = re.match(r"\s+([A-Za-z]+)\b", suffix)
    if symbol and not symbol[1].islower() and not symbol[1].istitle():
        return symbol[1]
    return ""


def _convert_symbol(value: Decimal, source: str, target: str) -> Decimal:
    if not source or not target or source == target:
        return value
    left, right = (re.fullmatch(r"([kMGT]?)(Wh|W|J|Hz|B)", s) for s in (source, target))
    if not left or not right or left[2] != right[2]:
        raise ValueError("Incompatible unit symbols")
    return value * _SI_PREFIX[left[1]] / _SI_PREFIX[right[1]]


def _quantity(quote: str, source: str, used: set[int], period: str = "", metric: str = "",
              *, current_level: bool = False):
    # Match a whole source token, including its sign, scale, currency and percent suffix.
    quote = quote.strip().lower()
    token = _QUANTITY.search(quote)
    if not token or _QUANTITY.search(quote, token.end()) or not _span(quote, source):
        raise ValueError("Uncited quantity")
    for match in _QUANTITY.finditer(source.lower()):
        if match.start() in used or match[0].strip() != token[0].strip():
            continue
        left, right = source[:match.start()], source[match.end():]
        if not left.lower().endswith(quote[:token.start()]) or not right.lower().startswith(quote[token.end():]):
            continue
        if left.endswith(("-", "+", "−", "£", "$", "€")) or re.match(r"[\w%]", right):
            continue
        if current_level and (re.search(r"\b(?:from|by|versus|compared (?:with|to))\s*$", left, re.I)
                              or re.match(r"\s+to\s+[$£€]?\d", right, re.I)):
            continue
        # The same sentence can describe several metrics or several periods.
        # Reject a quote taken from a different comparison or a second series.
        split = (r";|\b(?:and|while|but|versus|compared with|up from|down from|after|following)\b"
                 r"|\bfrom\s+(?=q[1-4]\b)")
        prefix = re.split(split, left, flags=re.I)[-1]
        local = prefix + match[0] + re.split(split, right, flags=re.I)[0]
        # A single date can introduce a whole sentence. Never move it from
        # one dated comparison to another.
        if period and not _span(period, local) and not (
            re.fullmatch(_MONTH.pattern + r" quarter", period.lower())
            and _span(period.split()[0], local)
        ) and not (
            _span(period, source) and not re.search(r"\b(?:q[1-4]|(?:19|20)\d\d|quarters?|years?)\b", local, re.I)
        ):
            continue
        if used and (not metric or not _span(metric, local)):
            if re.search(r"\b\w+\s+(?:was|were|is|are|reached|stood|hit)\b", prefix, re.I):
                continue
        # The value can interrupt a metric phrase ("price of $8 per item").
        without_value = re.sub(r"(?:\bof\s+)?" + re.escape(match[0].strip()), "", local, count=1, flags=re.I)
        without_value = " ".join(without_value.split())
        plain = re.sub(r"\b(?:the|final|reported|quarterly|q[1-4])\b|,", " ", local, flags=re.I)
        if metric and not (_span(metric, local) or _span(metric, " ".join(plain.split())) or _span(metric, without_value)
                           or (used and _span(metric, source))):
            continue
        used.add(match.start())
        value, unit = _value(match)
        if not match["unit"] and unit == "number":
            headings = set(_TABLE_UNITS.findall(source.lower()))
            if len(headings) > 1:
                raise ValueError("Ambiguous table scale")
            if headings:
                scale, currency = headings.pop()
                value *= _SCALE[scale]
                unit = _CURRENCY[currency]
        return value, unit, local.lower(), _unit_symbol(source[match.start():])
    raise ValueError("Uncited quantity")


def _period(text: str, cadence: str, clause: str = "") -> int | None:
    """Index explicit periods only. Never manufacture dates from the order of an array."""
    text = text.lower()
    year = _YEAR.search(text)
    if not year and len(_YEAR.findall(clause)) == 1:
        year = _YEAR.search(clause)
    y = int(year[0]) if year else 0
    q = _quarter_number(text)
    if len(_YEAR.findall(text)) > 1 or len(re.findall(r"\bq[1-4]\b", text)) > 1:
        raise ValueError("Ambiguous date")
    if cadence == "year":
        if q or "quarter" in text:
            raise ValueError("Quarter is not an annual result")
        return y or None
    if cadence == "quarter":
        if re.fullmatch(r"(?:the )?(?:first|second|third|fourth)", text):
            q = _quarter_number(text + " quarter")
        if q:
            return y * 4 + q
        if ("quarter" not in text
                and not re.search(r"\b(?:march 31|june 30|september 30|december 31)\b", text)
                and not re.fullmatch(r"(?:march|june|september|december) (?:19|20)\d\d", text)):
            return None
    if cadence in {"month", "quarter"}:
        for i, name in enumerate(month_name):
            if i and _span(name, text):
                return y * 12 + i if cadence == "month" else y * 4 + (i + 2) // 3
    return None


def extract_measurement(raw: object, *, conditions: dict[str, str], facts: dict[str, str]) -> Extracted:
    """Resolve only cited fields. A caller can distinguish an invalid record from no numeric test."""
    # Old saved replies predate the calculation field; the provider schema
    # still requires it for all new requests.
    test = Measurement.model_validate({"calculation": "direct", **raw} if isinstance(raw, dict) else raw)
    if not 1 <= test.count <= 100 or not 1 <= len(test.readings) <= 100:
        raise ValueError("Invalid observation count")
    condition = conditions.get(test.condition_id, "")
    # Compare the noun phrases immediately before the same metric, not the
    # surrounding investor rationale. Distinct modifiers mark different scopes.
    def modifier(source: str, metric: str):
        found = re.search(r"(\w+)\s+" + re.escape(metric) + r"\b", source, re.I)
        return found[1].lower() if found else ""
    if not condition or not (any(_span(test.metric, c) for c in conditions.values())
                             or _metric_span(test, condition)):
        raise ValueError("Uncited metric")
    if _QUANTITY.search(test.threshold):
        limit, unit, _, symbol = _quantity(test.threshold, condition, set())
    elif _span(test.threshold, condition):
        limit, unit, symbol = None, "", ""
    else:
        raise ValueError("Uncited comparison")
    if (test.calculation in {"direct", "change", "ratio"} and len(test.readings) == 2
            and any(r.status in {"forecast", "other"} for r in test.readings)
            and re.search(r"\b(?:plan|budget|forecast|estimate|guidance|projection|underwriting)\b", condition, re.I)):
        test.calculation = "benchmark"
    if test.calculation == "direct" and test.count == 1 and len(test.readings) > 1:
        if test.kind != "level" and unit in {"%", "points"} and limit is not None:
            test.calculation = "change"
        elif re.search(r"\b(?:half[ -]year|calendar half|full[ -]year|annual)\b", condition, re.I) and all(
            _quarter_number(r.period.lower()) for r in test.readings
        ):
            test.calculation = "sum"
    observations = []
    used: dict[str, set[int]] = {}
    seen_metrics: dict[str, set[str]] = {}
    quoted_units: dict[str, set[str]] = {}
    labels: dict[str, set[str]] = {}
    if test.cadence == "quarter" or test.calculation == "sum":
        for r in test.readings:
            names = labels.setdefault(r.fact_id, set())
            if r.metric:
                names.add(r.metric.lower())
    date_labels = (test.calculation == "sum" and test.cadence == "quarter" and len(labels) == 1
                   and all(_ROW_DATE.fullmatch(r.metric) and r.metric.lower() == r.period.lower()
                           for r in test.readings))
    if date_labels:
        key = next(iter(labels))
        label = _series_metric(facts.get(key, ""), test, conditions)
        labels[key] = {label.lower()}
        for reading in test.readings:
            reading.metric = label
    tables = {key: _dated_rows(facts.get(key, ""), names) for key, names in labels.items()}
    if date_labels and not any(tables.values()):
        raise ValueError("Expected a single dated series")
    selected_rows: set[tuple[str, int]] = set()
    # Anchor the full metric first, even when a model returns an abbreviated
    # historical clause before the current one. Restore input pairing below.
    def source_order(pair):
        _, reading = pair
        source = facts.get(reading.fact_id, "").lower()
        offset = source.find(reading.quantity.lower())
        return reading.fact_id, offset if offset >= 0 else len(source)

    for index, reading in sorted(enumerate(test.readings), key=source_order):
        source = facts.get(reading.fact_id, "")
        rows = tables.get(reading.fact_id)
        if rows and not reading.metric:
            reading.metric = next(iter(labels[reading.fact_id]))
        if not reading.metric and not used.get(reading.fact_id):
            raise ValueError("Uncited reported metric")
        period = reading.period
        if test.count == 1 and not _span(period, source) and (
            not (_MONTH.search(period.lower()) or _YEAR.search(period) or _quarter_number(period.lower()))
            or any(_span(period, other) for other in facts.values())
        ):
            # A label such as "current reporting period" is not a date. Do
            # not use it as evidence. Any explicit deadline is checked below.
            period = ""
        metrics = seen_metrics.setdefault(reading.fact_id, set())
        quantity = reading.quantity.strip()
        if rows:
            row_id = _period(period, "quarter")
            if row_id not in rows or (reading.fact_id, row_id) in selected_rows:
                raise ValueError("Missing or reused table period")
            source, amount = rows[row_id]
            if not _span(period, source.partition(":")[2]) or quantity.lower() != amount.lower():
                raise ValueError("Uncited table reading")
            selected_rows.add((reading.fact_id, row_id))
        units = quoted_units.setdefault(reading.fact_id, set())
        token = _QUANTITY.match(quantity.lower())
        if token and (suffix := quantity[token.end():].strip()):
            if _span(quantity, source):
                units.add(suffix)
            elif suffix in units and test.calculation == "sum":
                # A repeated unit is sometimes omitted after "and". Do not
                # throw away a different explicit unit at the second value.
                raw = quantity[:token.end()]
                if re.search(re.escape(raw) + r"(?=\s+(?:in|for|during)\b|[,;.]|$)", source, re.I):
                    quantity = raw
        value, observed_unit, clause, reading_symbol = _quantity(
            quantity, source, set() if rows else used.setdefault(reading.fact_id, set()), period,
            "" if reading.metric in metrics and not _span(reading.metric, source) else reading.metric,
            current_level=limit is not None and test.kind == "level" and test.count == 1
                          and test.calculation == "direct",
        )
        if not symbol and test.calculation != "direct":
            symbol = reading_symbol
        value = _convert_symbol(value, reading_symbol, symbol)
        metrics.add(reading.metric)
        if reading.metric and reading.metric.lower().split()[-1:] == test.metric.lower().split()[-1:]:
            head = test.metric.split()[-1]
            target, reported = modifier(condition, head), modifier(clause, head)
            if (target and reported and target != reported and target.isalpha() and reported.isalpha()
                    and not re.search(r"\b(?:that|this|same)\s+" + re.escape(test.metric), condition, re.I)):
                if _terms(target) and _terms(reported):
                    raise ValueError("Different metric qualifiers")
        actual = reading.status == "actual" and not _UNCONFIRMED.search(
            re.sub(r"\b(in|for|during|through|of) may\b", r"\1", clause)
        )
        cadence = "quarter" if test.calculation == "sum" else test.cadence
        observations.append((index, Observation(value, observed_unit, _period(period, cadence, clause),
                                                actual, clause)))
    ordered = tuple(obs for _, obs in sorted(observations))
    if test.calculation == "sum" and any(tables.values()):
        # Consecutive quarters are not enough: an older run can breach when
        # the most recent window does not. The source need not be sorted.
        rows = next(iter(tables.values()))
        if (len(tables) != 1 or not rows
                or {o.period for o in ordered} != set(range(max(rows) - len(ordered) + 1, max(rows) + 1))):
            raise ValueError("Incomplete or stale table window")
    return Extracted(test, limit, unit or ordered[0].unit, ordered)

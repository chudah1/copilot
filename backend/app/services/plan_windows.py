"""Establish comparable source windows independently of the proposed arithmetic."""
import re

from app.services.alert_measurements import Reading, _span
from app.services.condition_verification import (
    _MONTH, _NAMED_QUARTER, _QUANTITY, _UNCONFIRMED, _YEAR, _quarter_number,
)
from app.services.plan_change import _DURATION, _duration
from app.services.plan_operands import normalize_numbers
from app.services.plan_predicate import Predicate


_YOY = re.compile(r"\b(?:year[ -](?:on|over)[ -]year|yoy|same quarter (?:a year (?:earlier|ago)|"
                  r"(?:prior|last|previous) year))\b")
_PRIOR = re.compile(r"\b(?:(?:prior|last|previous) year|(?:a|one|1) year (?:earlier|ago))\b")
_OTHER = re.compile(r"\b(?:next|upcoming|future|preliminary|provisional|anticipated|planned|"
                    r"estimated|fy\d+|h[12]|[1-4]q|half|annual|ytd|earlier|ago|years?|"
                    r"prior|previous|last|periods?|seasons?|days?|weeks?|months?|quarters?|q[1-4])\b")
_SIDE = re.compile(r"\b(before|after|following|under the new)\b")
_END = re.compile(r"[,;:.!?]|\b(?:to|with|and|versus|vs|against)\b(?= (?:the )?(?:first )?\d+[ -])")
_PARTIAL = re.compile(r"(?:[+−–—/-]|\d\s*(?:[.,]|\bto|\bor|\band))\s*$")


def _require(ok):
    if not ok:
        raise ValueError("Unproven comparison window")


def _windows(text, anchors=None):
    normalized = normalize_numbers(text)
    durations = list(_DURATION.finditer(normalized))
    sides = list(_SIDE.finditer(normalized))
    _require(len(durations) == len(sides) and not _OTHER.search(_DURATION.sub("", normalized)))
    pairs = []
    for duration, side in zip(durations, sides):
        prefix = normalized[:duration.start()]
        _require(duration[1] and not _PARTIAL.search(prefix) and duration.end() < side.start()
                 and not normalized[duration.end():side.start()].strip())
        if side[0] == "under the new":
            _require(prefix.endswith("first "))
        if anchors is not None:
            # Check the full fact, not just a model's shortened period quote.
            anchor = _END.split(normalized[side.end():], 1)[0].strip()
            if side[0] == "under the new":
                _require(anchor)
                anchors["regime"].add(anchor)
            elif anchor:
                key = "prior_clause" if side[0] == "before" and re.fullmatch(r"the \w+ \w+ed", anchor) else "event"
                anchors[key].add(re.sub(r"^(?:the|a|an) ", "", anchor))
        pairs.append((_duration(duration[0]), int(side[0] != "before")))
    return pairs


def _quarter(source):
    _require(len(_NAMED_QUARTER.findall(source)) == 1)
    years = _YEAR.findall(source)
    relative = _PRIOR.findall(source)
    _require(len(years) + len(relative) <= 1)
    rest = _PRIOR.sub("", _NAMED_QUARTER.sub("", source))
    _require(not _OTHER.search(rest))
    return _quarter_number(source), int(years[0]) if years else -int(bool(relative))


def comparison_periods(rule: Predicate, readings: list[Reading], facts: dict[str, str]) -> list[int]:
    """Return 1 for current, 0 for prior. Fact order only controls heading inheritance."""
    _require(rule.unit == "points" and rule.kind in {"increase", "decrease"} and rule.count == 1)
    definition = rule.text.lower()
    _require(not _MONTH.search(definition) and not _YEAR.search(definition))
    annual = bool(_YOY.search(definition))
    if annual:
        _require(rule.cadence == "quarter" and not _DURATION.search(normalize_numbers(definition))
                 and len(_NAMED_QUARTER.findall(definition)) <= 1)
    else:
        anchors = {"event": set(), "prior_clause": set(), "regime": set()}
        windows = _windows(definition, anchors)
        _require(len(windows) == 2 and windows[0][0] == windows[1][0] and windows[0][0][0] > 0
                 and windows[0][1] != windows[1][1])

    by_fact = {}
    for reading in readings:
        _require(reading.status == "actual" and reading.period.strip() and reading.fact_id in facts)
        _require(re.fullmatch(r"fact[1-9]\d*", reading.fact_id))
        by_fact.setdefault(int(reading.fact_id[4:]), []).append(reading.period.lower())
    periods = {}
    for index in sorted(by_fact):
        source = facts[f"fact{index}"].lower()
        _require(len(source) <= 4000 and not _UNCONFIRMED.search(source) and not _MONTH.search(source))
        if annual and not _NAMED_QUARTER.search(source):
            # Never infer a date from array order. An exact shared heading can
            # cover contiguous readings only, with no intervening date.
            _require(not _YEAR.search(source) and not _OTHER.search(source))
            if index - 1 not in periods:
                heading = facts.get(f"fact{index - 1}", "").lower()
                _require(not _QUANTITY.search(heading) and not _UNCONFIRMED.search(heading)
                         and not _MONTH.search(heading))
            source = heading
        else:
            heading = source
        _require(all(_span(label, source) for label in by_fact[index]))
        if annual:
            period = _quarter(source)
            _require(all(_quarter(label) == period for label in by_fact[index]))
            periods[index] = period
        else:
            observed = _windows(source, anchors)
            _require(not _YEAR.search(source) and len(observed) == 1 and observed[0] in windows
                     and all(_windows(label) == observed for label in by_fact[index]))
            periods[index] = observed[0]
    values = set(periods.values())
    _require(len(values) == 2)
    previous, current = sorted(values)
    _require(previous[0] == current[0] and current[1] - previous[1] == 1)
    if annual:
        _require(_quarter_number(definition) in {None, current[0]})
    else:
        # A prior change clause can introduce a new regime without naming
        # the event. Otherwise both sides must refer to the same event.
        if not anchors["regime"]:
            anchors["event"].update(anchors["prior_clause"])
        _require(all(len(names) <= 1 for names in anchors.values()))
    result = [int(periods[int(r.fact_id[4:])] == current) for r in readings]
    _require(min(result.count(0), result.count(1)) >= 2)
    return result

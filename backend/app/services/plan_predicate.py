"""Compile the cited exit independently of the proposed arithmetic."""
from dataclasses import dataclass
from decimal import Decimal
import re

from app.services.alert_measurements import Measurement, _metric_span, _span
from app.services.currencies import CURRENCIES
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _QUANTITY, _QUARTER, _YEAR, _comparison, _quarter_number, _terms, _test, _value,
)
from app.services.plan_operands import normalize_numbers


@dataclass(frozen=True)
class Predicate:
    condition: str
    operator: str
    limit: Decimal
    unit: str
    threshold: str
    kind: str
    cadence: str
    count: int
    text: str


_INVERSE = {">=": "<", "<=": ">", ">": "<=", "<": ">="}
_REFERENCE = re.compile(r"\b(above|over|below|under) (?:that|this|the same) (ceiling|floor|limit|threshold)\b")
_POINTER = re.compile(r"\b(?:that|this|same) (?:measure|rate|ratio|metric|basis|share)\b")


def _normalize(text: str) -> str:
    text = normalize_numbers(text.lower())
    text = re.sub(r"\boz\b", "ounces", text)
    text = re.sub(r"\bat or below\b", "at most", text)
    text = re.sub(r"\bat or above\b", "at least", text)
    return re.sub(r"\bexceeds\b", "exceed", text)


def _require(ok):
    if not ok:
        raise ValueError("Unsupported or ambiguous exit predicate")


def _single_scope(text, cadence):
    # This proof handles a single recurring test. Dated and compound conditions
    # need separate evidence for each restriction.
    _require(not (_YEAR.search(text) or _MONTH.search(text) or _quarter_number(text)))
    _require(not re.search(r"\b(?:never|not|unless|except)\b|n['’]t\b", text))
    _require(not re.search(r"\b(?:and|or)\b(?! (?:i\b|my\b|we\b|higher\b|lower\b|more\b|less\b))", text))
    _require(cadence == "month" or not re.search(r"\b(?:monthly|months?)\b", text))
    _require(cadence == "quarter" or not _QUARTER.search(text))
    _require(cadence == "year" or not _ANNUAL.search(text))


def _rule(text, stop):
    _require(sum(bool(_comparison(text, n)) for n in _QUANTITY.finditer(text)) == 1)
    rule = _test(text, stop=stop)
    _require(rule)
    return rule


def _linked_exit(target, stop, operator, limit_text, currency):
    # A demonstrative can replace a metric, but it cannot introduce a new
    # subject (e.g. "other costs above that ceiling"). Scope terms on the
    # stop must be accounted for even if the numerical thresholds coincide.
    incidental = {"exit", "sell", "leave", "close", "position", "come", "closed", "completed",
                  "fully", "settled", "settlement", "month", "ceiling", "floor", "limit",
                  "ending", "rate", "ratio", "share", "reading", "figure", "value"}
    subject = _terms(stop) - incidental
    if re.search(r"\b(?:minus|less(?! (?:than|or|$))|deducting|net of) [a-z]", target):
        subject.discard("net")
    if currency and re.search(r"\bper\b", stop) and re.search(r"\bper\b", target):
        subject -= {"cost", "amount"}
    _require(subject <= _terms(target))
    pointer = _POINTER.search(stop) or re.search(
        r"\b(?:that|this) " + re.escape(limit_text) + (r" floor\b" if operator == "<" else r" ceiling\b"), stop)
    _require(subject or pointer or _REFERENCE.search(stop))


def bind_predicate(test: Measurement, conditions: dict[str, str]) -> Predicate:
    """A must-hold target alone cannot authorize a breach; require a linked exit."""
    source = conditions.get(test.condition_id, "")
    target = test.condition_id.startswith("must")
    _require(source and (target or test.condition_id.startswith("break")))
    _require(0 < len(test.threshold) <= 160)
    text = {k: _normalize(v) for k, v in conditions.items() if k.startswith(("break", "must"))}
    exits = [k for k, v in text.items() if k.startswith("break") and
             (_QUANTITY.search(v) or _REFERENCE.search(v))]
    _require(len(exits) == 1)
    exit_id = exits[0]
    stop = text[exit_id]
    _require(target or test.condition_id == exit_id)
    exit_quote = target and not _span(test.threshold, source)
    _require(_span(test.threshold, conditions[exit_id] if exit_quote else source))
    _single_scope(stop, test.cadence)
    # A signed gap is already oriented by the two series. Applying the
    # "decrease" sign again would turn a shortfall into an improvement.
    spread = (not target and test.calculation == "change" and re.search(
        r"\b(?:gap|spread|shortfall|deficit)\b", stop) and re.search(r"\bpercentage points?\b", stop))
    _require(_span(test.metric, source) or _metric_span(test, source) or
             (not target and (_POINTER.search(stop) or spread) and
              any(k.startswith("must") and _span(test.metric, v) for k, v in conditions.items())))
    rule = _rule(text[test.condition_id], stop=not target)
    amounts = list(_QUANTITY.finditer(_normalize(test.threshold)))
    _require(len(amounts) == 1 and _value(amounts[0]) == (rule.threshold, rule.unit))
    # When the same threshold appears twice, a reading may quote the target
    # but use the explicit exit operator. Both rules must agree below.
    explicit_exit = target and _QUANTITY.search(stop) and test.operator == _INVERSE.get(rule.op)
    _require(explicit_exit or (_INVERSE.get(rule.op) if exit_quote else rule.op) == test.operator)
    operator = rule.op
    if target:
        _single_scope(text[test.condition_id], test.cadence)
        _require(sum(k.startswith("must") and bool(_test(v, stop=False)) for k, v in text.items()) == 1)
        operator = _INVERSE.get(rule.op)
        _require(operator)
        _linked_exit(text[test.condition_id], stop, operator, _normalize(test.threshold), rule.unit in CURRENCIES)
        if _QUANTITY.search(stop):
            exit_rule = _rule(stop, stop=True)
            _require((exit_rule.threshold, exit_rule.unit, exit_rule.direction, exit_rule.count,
                      exit_rule.op) == (rule.threshold, rule.unit, rule.direction, rule.count, operator))
            _require(not exit_rule.period or exit_rule.period == test.cadence)
            if rule.unit == "points":
                _require(bool(re.search(r"(?<![a-z])(?:basis points?|bps?)\b", stop)) ==
                         bool(re.search(r"(?<![a-z])(?:basis points?|bps?)\b", test.threshold, re.I)))
        else:
            references = _REFERENCE.findall(stop)
            _require(len(references) == 1)
            word, label = references[0]
            _require(operator == ("<" if word in {"below", "under"} else ">"))
            _require(label in {"limit", "threshold", "floor" if operator == "<" else "ceiling"})
    kind = {-1: "decrease", 0: "level", 1: "increase"}[rule.direction]
    _require(test.kind == kind or (spread and kind == "level" and test.kind == "decrease"))
    _require(not rule.period or rule.period == test.cadence)
    # An aggregate window has one output even though multiple quarters contribute;
    # its coverage is checked again against every leaf in the proposed sum.
    count = rule.count
    if test.calculation == "sum" and kind != "level" and re.search(r"\b(first|last) \d+ (?:fiscal )?quarters\b", stop):
        count = 1
    _require(test.count in {count, rule.count} or (count == 1 and test.count == 2 and kind != "level"))
    unit = rule.unit
    if kind == "level" and test.calculation == "ratio" and re.search(
            r"(?<![a-z])(?:basis points?|bps?)\b", test.threshold, re.I):
        # _value has scaled basis points by 100; this is a level, not a difference of rates.
        unit = "%"
    definition = " ".join(v for k, v in conditions.items() if k.startswith("must"))
    return Predicate(conditions[exit_id], operator, rule.threshold, unit, test.threshold,
                     kind, test.cadence, count, f"{definition} {conditions[exit_id]}".strip())

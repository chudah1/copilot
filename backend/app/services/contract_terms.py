"""Compile a single, explicit exit limit from the investor's source text."""
from dataclasses import dataclass
from fractions import Fraction
import re

from app.services.calculation_exit import _ACTION, _NEGATED_ACTION, _QUALIFIER
from app.services.calculation_rules import condition_references
from app.services.condition_verification import (
    _AFTER, _ANNUAL, _BEFORE, _COMPARISONS, _COUNT, _DOWN, _QUARTER, _UNCONFIRMED, _UP,
)
from app.services.figure_catalog import Figure
from app.services.financial_basis import has_scaled_basis
from app.services.plan_operands import normalize_numbers
from app.services.plan_predicate import _single_scope


@dataclass(frozen=True)
class Terms:
    limit: str
    operator: str
    kind: str
    threshold: str
    unit: str
    value: Fraction
    label: str | None
    factors: tuple[str, ...]
    cadence: str


_FACTOR = re.compile(r"\b(?:multiply|multiplied|multiplying|scaled?) (?:it )?by\s*$")
_EXIT = re.compile(
    r"(?:\b(?:would|will) make (?:me|us) )?(?:"
    + _ACTION.pattern + r"|\bends? it for (?:me|us)\b"
    r"|\b(?:walk|get out)(?=\s+(?:if|when|on|at)\b|[.!]?$))"
)
_UPPER = re.compile(r"\b(?:exceed(?:s|ed)?|tops|topped)\s*$")
_LOWER = re.compile(r"\b(?:falls?|fell|fallen) short of\s*$")
_PER = re.compile(r"(?:\s+(?:per|an?)\s+|\s*/\s*)([a-z]+)\b")
_LABEL = re.compile(r"\s+(times|months?|years?|quarters?|weeks?|days?)\b")
_FIRST_WINDOW = re.compile(r"\b(?:the )?first (\d{1,4})[ -](days?|weeks?)\b")
_WINDOW_REF = re.compile(r"\b(?:those|these|(?:the )?first) (\d{1,4})[ -](days?|weeks?)\b")


def _comparison_prefix(prefix: str) -> str:
    return _LOWER.sub("below ", _UPPER.sub("above ", prefix))


def _unconfirmed(text: str) -> bool:
    # "Project" in a noun phrase is not a forecast. Retain the verb in
    # "we project costs", "they project" and "projected costs".
    text = re.sub(r"\b(the|a|of|per|each|original) project (?=[a-z])", r"\1 ", text)
    return bool(_UNCONFIRMED.search(text))


def _quantity(f: Figure, text: str, definition: str):
    unit, value, end, label = f.unit, f.value, f.end, None
    if unit == "fraction":
        unit, value = "%", value * 100
    elif unit in ("$", "£", "€"):
        if basis := _PER.match(text, end):
            end, label = basis.end(), "per " + basis[1]
            unit += "/" + basis[1]
    elif unit == "number":
        if suffix := _LABEL.match(text, end):
            end, label = suffix.end(), suffix[1]
            if label != "times":
                unit = label.removesuffix("s")
        elif f.quote.lower().endswith("x"):
            label = "times"
        elif count := re.match(r"\s+([a-z]{3,24}s)\b", text[end:]):
            if re.search(r"\b" + count[1] + r"\b", definition):
                label, end = count[1], end + count.end()
    return end, unit, value, label


def _kind(prefix: str, word: str) -> str:
    # "Falls below" and "falls to less than" both specify a level.
    if word in ("below", "above", "under", "over", "exceed") or re.search(r"\bto\s*$", prefix):
        return "level"
    # A directional verb must govern the comparison: "gains cover less
    # than" isn't an increase, whereas "grew by less than" is.
    motion = re.sub(r"\s+(?:of|by)\s*$", "", prefix.rstrip()).rsplit(" ", 1)[-1]
    decrease = _DOWN.fullmatch(motion) or re.fullmatch(r"contraction|contracts?|contracted", motion)
    increase = _UP.fullmatch(motion) or re.fullmatch(r"expansion|expands?|expanded", motion)
    return "decrease" if decrease else "increase" if increase else "level"


def _cadence(scope: str, definition: str) -> str | None:
    # Remove the measured duration before checking for repeated results.
    # "The first quarter this happens" means any first breach, not Q1.
    scope = re.sub(r"\bthe first quarter (?=this|that|where|in which)", "a quarter ", scope)
    scope, definition = normalize_numbers(scope), normalize_numbers(definition)
    fixed = _FIRST_WINDOW.findall(definition)
    if fixed:
        if (len(fixed) != 1 or not int(fixed[0][0]) or fixed != _WINDOW_REF.findall(scope)
                or re.search(r"\b(?:rolling|trailing|every|consecutive)\b", scope + " " + definition)):
            return None
        scope, definition = _WINDOW_REF.sub("", scope), _FIRST_WINDOW.sub("", definition)
    text = scope + " " + definition
    if _QUALIFIER.search(text) or any(m[1] != "1" for m in _COUNT.finditer(text)):
        return None
    cadence = ("quarter" if _QUARTER.search(text) else "year" if _ANNUAL.search(text)
               else "month" if re.search(r"\b(?:month|monthly)\b", text) else "other")
    try:
        _single_scope(scope, cadence)
    except ValueError:
        return None
    return cadence


def terms(conditions: tuple, sources: dict[str, str], catalog: dict[str, Figure]) -> Terms | None:
    expected = {k: v for k, v in condition_references(conditions).items() if not k.startswith("why")}
    exits = [k for k in sources if k.startswith("break")]
    if sources != expected or len(exits) != 1:
        return None
    key = exits[0]
    stop = sources[key].lower()
    definition = " ".join(v for k, v in sources.items() if k.startswith("must")).lower()
    actions = list(_EXIT.finditer(stop))
    if len(actions) != 1:
        return None
    action = actions[0]
    # Allow "I would sell", but not "sales would be lower" or "I could sell".
    evidence = re.sub(r"\b(?:would|will)\s*$", "", stop[:action.start()]) + " " + stop[action.end():]
    if (_NEGATED_ACTION.search(stop) or has_scaled_basis(stop) or _EXIT.search(definition)
            or _unconfirmed(evidence + " " + definition)
            or len(re.findall(r"\b(?:if|when)\b", stop)) > 1
            or re.search(r"\band\b", stop[action.end():])):
        return None
    factors = []
    limits = []
    for ref, f in catalog.items():
        if f.key not in sources or sources[f.key][f.start:f.end] != f.quote:
            return None
        prefix = _comparison_prefix(sources[f.key][:f.start].lower())
        if f.key != key:
            if _BEFORE.search(prefix) or _AFTER.match(sources[f.key][f.end:].lower()):
                return None
            if f.unit == "number" and _FACTOR.search(prefix):
                factors.append(ref)
            continue
        end, unit, value, label = _quantity(f, stop, definition)
        before = _BEFORE.search(prefix)
        after = _AFTER.match(stop[end:])
        if before and after:
            return None
        if before or after:
            word = (before[1] or before[2]) if before else after[1]
            kind = _kind(prefix[:before.start()] if before else prefix, word)
            if re.match(r"\s+of (?:the |its )?(?:last|previous|prior|preceding|earlier)\b", stop[end:]):
                return None
            if unit == "points" and kind == "level":
                unit = "%"
            scope = stop[:f.start] + " LIMIT " + stop[end:]
            limits.append((ref, _COMPARISONS.get(word, word), kind, sources[key][f.start:end],
                           unit, value, label))
    if len(limits) != 1:
        return None
    cadence = _cadence(scope, definition)
    return Terms(*limits[0], tuple(factors), cadence) if cadence else None

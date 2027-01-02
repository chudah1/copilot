"""Reject explicit contradictions before two readers can agree on the wrong test."""
import re

from app.services.calculation_grounding import _NET
from app.services.currencies import CURRENCIES
from app.services.condition_verification import _ANNUAL, _DOWN, _QUARTER, _UP, _terms
from app.services.contract_terms import (
    Terms, _EXIT, _FIRST_WINDOW, _WINDOW_REF, _comparison_prefix,
)
from app.services.plan_operands import _date, normalize_numbers


_MONTHLY = re.compile(r"\b(?:monthly|month[ -]end|(?:this|last|the|each|one|1) month)\b")
_PARTIAL = re.compile(r"\b(?:[ymq]td|(?:year|month|quarter)[ -]to[ -]date|half[ -]year|semiannual)\b")
_WINDOW = re.compile(r"\b(\d+)[ -]months?\b")
_ORDINAL_PERIOD = re.compile(r"\b(?:first|second|third|fourth) full (?:month|quarter|year)\b")
_RESULT_WORDS = {
    "amount", "average", "combined", "cover", "coverage", "figure", "limit", "margin", "measure",
    "month", "pooled", "rate", "ratio", "reading", "share", "spread", "value",
}
_MOTION = {
    "came", "come", "contraction", "contract", "contracted", "decline", "decrease", "exceed",
    "exceeded", "expansion", "fall", "increase", "leave", "rise", "went",
}
_EXCLUSION = re.compile(r"\b(?:exclud\w*|without|minus|less)\b")


def _result_label(extra: set[str], subject: str, definition: str, event: str,
                  why: str, rule: Terms) -> bool:
    """A short result name must be tied to an independently grounded formula.

    Never use the rationale as a bag of allowed words: that would silently
    authorize new geographies, customer groups and reporting restrictions.
    """
    observed = _terms(event)
    if len(_terms(definition) & observed) < 2:
        return False
    rationale = _terms(why or "")
    if rule.kind != "level" and len(extra) == 1:
        # A compound and its short form ("workload" / "load"). Require
        # the original denominator to be present in the report as well.
        word = next(iter(extra))
        basis = re.search(r"\bper ([a-z]+)\b", definition)
        return bool(basis and _terms(basis[1]) <= observed
                    and word in rationale and len(word) >= 4
                    and any(w != word and w.endswith(word) for w in _terms(definition))
                    and re.search(r"\bper " + word + r"\s*[.]?$", subject))
    if rule.unit in CURRENCIES:
        # An explicitly named transaction can describe a cost difference.
        effect = re.search(r"\b([a-z]+) (?:added|adds) (?:over|above|more than)\s+to "
                           r"(?:the |my )?(?:annual |quarterly )?(?:bill|costs?|total)\b", subject)
        return bool(effect and effect[1] in rationale and extra <= _terms(effect[0])
                    and re.search(r"\b(?:compare\w*|difference)\b", definition))
    if rule.unit != "%":
        return False
    # A demonstrative can rename a derived amount, but the denominator
    # must be verbatim and the report must describe the corresponding action.
    pointer = re.search(r"\b(?:this|that) (?:final )?([a-z]+) (?:above|below|over|under)\s+of "
                        r"([a-z]+ [a-z]+)\b", subject)
    if pointer and extra == {pointer[1]} and pointer[2] in definition:
        root = re.sub(r"(?:ance|ment|ion)$", "", pointer[1])
        if root.startswith("dis") and _EXCLUSION.search(definition):
            root = root[3:]
        return len(root) >= 4 and root in observed
    # Exclusion-based ratios can have a named result rather than a restatement
    # of all the inputs. Anchor the subject in BOTH the rationale and report,
    # and the action in the rationale ("replace" / "replacement").
    if _EXCLUSION.search(definition) and re.search(r"\b(?:compare\w*|divide\w*)\b", definition):
        words = {word for word in extra if not _NET.fullmatch(word)}
        names = words & rationale & observed
        if len(names) == 1 and len(words) == 2:
            name, action = next(iter(names)), next(iter(words - names))
            root = re.sub(r"(?:ance|ment|ion)$", "", action)
            return bool(root != action and root in rationale
                        and re.search(rf"\b{name} {action}\b", subject))
    return False


def _windows(event: str) -> set[str]:
    # Distinguish a reporting window from a rate denominator ("per month")
    # and a quarter comparison ("Q3 last year" is still quarterly).
    dated = _date(event)
    periods = set()
    if _ANNUAL.search(event):
        periods.add("year")
    if _QUARTER.search(event):
        periods.add("quarter")
    if _MONTHLY.search(event):
        periods.add("month")
    if _PARTIAL.search(event):
        periods.add("partial")
    for window in _WINDOW.finditer(normalize_numbers(event)):
        periods.add({"1": "month", "3": "quarter", "12": "year"}.get(window[1], "partial"))
    # A fiscal year can end on a quarter-end date. An explicit reporting
    # window takes precedence over the date of its closing day.
    if dated and (not periods or dated[0] == "half"):
        periods.add(dated[0])
    return periods


def validate_scope(written: dict[str, str], facts: dict[str, str], rule: Terms, *, why: str = "") -> None:
    """A pointer can shorten a definition, not introduce a new subject or population."""
    definition = " ".join(v for k, v in written.items() if k.startswith("must")).lower()
    stop = " ".join(v for k, v in written.items() if k.startswith("break")).lower()
    event = " ".join(facts.values()).lower()
    before, threshold, after = stop.partition(rule.threshold.lower())
    if not threshold:
        raise ValueError("Missing written threshold")
    subject = _EXIT.sub("", _comparison_prefix(before) + " " + after)
    subject = _DOWN.sub("", _UP.sub("", subject))
    named = set(_ORDINAL_PERIOD.findall(definition + " " + stop))
    if named and (len(named) != 1 or set(_ORDINAL_PERIOD.findall(event)) != named):
        raise ValueError("Report conflicts with the written reporting window")
    fixed = _FIRST_WINDOW.findall(normalize_numbers(definition))
    if fixed:
        # Later "first X days" phrases may describe partitions of the
        # reporting window. The contract checks their coverage separately.
        reported = _FIRST_WINDOW.findall(normalize_numbers(event))
        if reported[:1] != fixed or any(
            unit != fixed[0][1] or int(n) >= int(fixed[0][0]) for n, unit in reported[1:]
        ):
            raise ValueError("Report conflicts with the written reporting window")
        subject = _WINDOW_REF.sub("", normalize_numbers(subject))
        # In "X% of available tickets were sold", bind both the population
        # and the reported action. Do not drop arbitrary qualifiers.
        passive = re.search(r"\bof ([a-z ]+?) (?:was|were) ([a-z]+)\b", subject)
        if (passive and _terms(passive[1]) <= _terms(definition)
                and _terms(passive[1] + " " + passive[2]) <= _terms(event)):
            subject = subject[:passive.start(2)] + subject[passive.end(2):]
    extra = _terms(subject) - _terms(definition) - _RESULT_WORDS - _MOTION
    if not definition or not stop or (extra and not _result_label(extra, subject, definition, event, why, rule)):
        raise ValueError("Exit changes the written measure")
    periods = _windows(event)
    if rule.cadence != "other" and periods - {rule.cadence}:
        raise ValueError("Report conflicts with the written reporting window")

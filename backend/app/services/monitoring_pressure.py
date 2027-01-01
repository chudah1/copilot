"""Check reported movement towards a written limit, independently of a breach."""
import re
from dataclasses import replace

from app.services.alert_measurements import _period
from app.services.calculation_rules import sentences
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _QUANTITY, _QUARTER, _UNCONFIRMED, _YEAR, _terms, _test, _value,
)
from app.services.monitoring import OPERATORS


def _date_or_unit(text):
    """Do not transfer a comparator belonging to a different product or segment."""
    rest = _MONTH.sub("", text)
    rest = re.sub(r"\b(?:q[1-4]|at|as|of|in|on|times?|for|the|previous|prior|last|preceding|"
                  r"quarter|month|year|earlier|first|second|third|fourth)\b", "", rest)
    return not re.search(r"[a-z]", rest)


def _adjacent(current, previous, cadence):
    if not cadence:
        cadence = "quarter" if _QUARTER.search(current) else "year" if _ANNUAL.search(current) else ""
    if not cadence:
        return False
    if (cadence == "quarter" and re.search(r"\b(?:year|annual|month|monthly)\b", current)
            or cadence == "year" and _QUARTER.search(current)):
        return False
    if re.search(r"\b(?:last|previous|prior|preceding) " + cadence + r"\b", previous):
        return (not _YEAR.search(previous) and not re.search(r"\b(?:prior|previous|last) " + cadence, current)
                and (cadence != "quarter" or _QUARTER.search(current) or _MONTH.search(current)))
    try:
        now, before = _period(current, cadence), _period(previous, cadence)
    except ValueError:
        return False
    if not now or not before:
        return False
    if _YEAR.search(current) and not _YEAR.search(previous) and cadence == "quarter":
        return (now - 1) % 4 + 1 == before + 1
    return now == before + 1


def _metric_end(prefix, metric):
    return max((m.end() for m in re.finditer(r"[a-z]+", prefix) if _terms(m[0]) & metric), default=0)


def _pair(source, rule, metric, stop):
    """Accept a single same-series comparison, never the first two numbers in a story."""
    # Reasons following the comparison can contain unrelated dates and amounts.
    text = re.split(r"\s+(?:as|because|due to|amid)\s+", source.lower(), maxsplit=1)[0]
    if (_UNCONFIRMED.search(text) or re.search(r"\bas (?:forecast|expected|predicted)\b", source, re.I)
            or re.search(r"\b(?:consensus|guidance|peer|industry|target|preliminary|pro forma|benchmark)\b", text)):
        return
    numbers = [n for n in _QUANTITY.finditer(text)
               if _value(n)[1] == rule.unit and not (rule.unit == "number" and _YEAR.fullmatch(n["number"]))]
    if len(numbers) != 2:
        return
    a, b = numbers
    prefix, between, tail = text[:a.start()], text[a.end():b.start()], text[b.end():]
    if (not metric <= _terms(text) or not metric & _terms(prefix)
            or re.search(r"\b(?:but|and|whereas|while|versus|instead|by)\b|;", prefix)
            or any(text[:m.start()].endswith(("−", "(", "-", "+", "$", "€", "£")) for m in numbers)):
        return
    now, prior = _value(a)[0], _value(b)[0]
    change = re.search(r"\b(down|up) from\s*$", between)
    if change:
        # Only a unit and date may interrupt the level and its comparison.
        gap = between[:change.start()]
        link = prefix[_metric_end(prefix, metric):].strip()
        if (not metric <= _terms(prefix) or not _date_or_unit(tail) or not _date_or_unit(gap)
                or not re.fullmatch(r"(?:was|is|at|of|stood at|came in at|(?:fell|rose|grew|declined) to|"
                                    r"(?:ended|closed) the (?:quarter|year|month) at|:)?", link)
                or (change[1] == "down") != (now < prior)
                or not _adjacent(prefix + gap, tail, rule.period)):
            return
    else:
        # A discount is negative even if the source prints its magnitude unsigned.
        bound = re.search(r"(?:%|percent)\s+or (more|less) (below|above)\b", stop)
        offset = re.match(r"\s*(below|above)\b(.+?),\s*(?:following|after) (?:an? )?$", between)
        direction = re.match(r"\s*(increase|gain|decline|drop|decrease)\b", tail)
        if (not bound or not offset or not direction or rule.unit != "%" or min(now, prior) < 0
                or rule.op not in {"<=", ">="}
                or _terms(_MONTH.sub("", tail[direction.end():])) - metric - {"previou", "preceding"}
                or not _terms(stop[bound.end():]) & _terms(offset[2])
                or not _adjacent(prefix + between, tail, rule.period)):
            return
        if bound[2] == "below":
            rule = replace(rule, op={"<=": ">=", ">=": "<="}[rule.op], threshold=-rule.threshold)
        if offset[1] == "below":
            now = -now
        if direction[1] not in {"increase", "gain"}:
            prior = -prior
    # Compare the *observed* loss of headroom with what remains. This policy
    # never asserts a forecast or establishes that an exit already happened.
    crossed = OPERATORS[rule.op]
    if not crossed(now, rule.threshold) and crossed(now + (now - prior), rule.threshold):
        return source


def pressure_observation(conditions, event):
    """Only warn on a direct, completed, unambiguous comparison for the written metric."""
    if len(conditions) != 3 or not conditions[1] or not conditions[2]:
        return
    exits = sentences(conditions[2])
    if len(exits) != 1:
        return
    stop = exits[0].lower()
    if (len(list(_QUANTITY.finditer(stop))) != 1 or
            re.search(r"\b(?:and|unless|not|except|never|consecutive|rolling|only if)\b|n['’]t\b", stop)):
        return
    rule = _test(stop, stop=True)
    if (not rule or rule.count != 1 or rule.year or rule.month or rule.quarter or rule.direction
            or rule.op not in {"<", "<=", ">", ">="}):
        return
    metric = rule.metric & _terms(conditions[1])
    if len(metric) < 2:
        return
    # Preserve a scope modifier even when only one field names the segment.
    required = metric.copy()
    for text in (conditions[1].lower(), stop):
        words = re.findall(r"[a-z]+", text)
        first = next((i for i, w in enumerate(words) if _terms(w) & metric), 0)
        if first:
            required |= _terms(words[first - 1]) - {"realised", "realized", "actual", "reported"}
    # A correction or a newer reading makes this two-value shortcut ambiguous.
    matches = [s for s in sentences(event) if metric <= _terms(s) and _QUANTITY.search(s.lower())]
    if len(matches) == 1 and len(matches[0]) <= 4000 and required <= _terms(matches[0]):
        return _pair(matches[0], rule, metric, stop)

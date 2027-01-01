"""Check reported movement towards a written limit, independently of a breach."""
import re
from dataclasses import replace

from app.services.alert_measurements import _period
from app.services.calculation_rules import sentences
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _QUANTITY, _QUARTER, _UNCONFIRMED, _YEAR, _terms, _test, _value,
)
from app.services.monitoring import OPERATORS


def unsupported_relative_change(analysis: str, event: str, conditions: tuple) -> bool:
    """An uncited explanation is not a source for a percentage change."""
    text = analysis.lower()
    sources = " ".join([event, *(s for s in conditions if s)]).lower()
    reported = {_value(m) for m in _QUANTITY.finditer(sources)}
    movement = r"(?:declin(?:e|ed)|fell|fall|loss|drop(?:ped)?|decreas(?:e|ed)|down|shrank|contraction)"
    for match in _QUANTITY.finditer(text):
        value, unit = _value(match)
        if unit != "%" or (value, unit) in reported:
            continue
        if (re.search(rf"\b{movement}\s+(?:of\s+|by\s+)?$", text[:match.start()])
                or re.match(rf"\s+{movement}\b", text[match.end():])):
            return True
    return False


def _date_or_unit(text):
    """Do not transfer a comparator belonging to a different product or segment."""
    rest = _MONTH.sub("", text)
    rest = re.sub(r"\b(?:q[1-4]|at|as|of|in|on|times?|for|the|previous|prior|last|preceding|"
                  r"latest|current|this|end|quarter|month|year|earlier|first|second|third|fourth)\b", "", rest)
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


_GROUPS = {"cohort", "batch", "vintage", "intake"}


def _group_metric(text):
    # A subject match alone (e.g. the same subscribers) doesn't identify
    # the measured outcome. Keep the full population and outcome together.
    if re.search(r"\b(?:still|continue|remain)\s+(?:to pay|paying)\b", text):
        text = re.sub(r"\b(?:still|continue|remain)\s+(?:to pay|paying)\b", "paid retention", text)
        text = re.sub(r"\bfor (?:a |their )?subscriptions?\b", "", text)
    text = re.sub(r"\b(?:i (?:track|watch|monitor)|on its)\b", "", text)
    return _terms(text) - _GROUPS


def _successive_groups(prefix, gap, tail, metric, must, direction):
    group, = metric
    current = re.fullmatch(
        rf"\s*for the (?:latest|current) (?:(monthly|quarterly|annual) )?{group}"
        r"(?: to reach that date)?\s*,?\s*", gap,
    )
    if (not current or not re.fullmatch(rf"\s*(?:for )?the (?:previous|prior|preceding) {group}[.!]?", tail)
            or re.findall(r"\b(?:monthly|quarterly|annual)\b", must) != ([current[1]] if current[1] else [])):
        return False
    subject = _group_metric(must)
    if re.search(r"[,;]|\b(?:with|despite|excluding|except|including|although)\b", prefix):
        return False
    link = prefix[_metric_end(prefix, subject):].strip()
    if link not in {"", "was", "is", "stood at", "at", "came in at"}:
        verbs = {"down": {"fell to", "declined to", "slipped to", "dropped to"},
                 "up": {"rose to", "grew to", "increased to", "climbed to"}}
        if link not in verbs[direction]:
            return False
    ordinal = r"\b(?:first|second|third|fourth|\d+)\b"
    return (len(subject) >= 2 and subject <= _group_metric(prefix)
            and re.findall(ordinal, must) == re.findall(ordinal, prefix))


def _pair(source, rule, metric, stop, must):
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
    grouped = len(metric) == 1 and metric <= _GROUPS
    if (not metric <= _terms(text) or (not grouped and not metric & _terms(prefix))
            or re.search(r"\b(?:but|and|whereas|while|versus|instead|by)\b|;", prefix)
            or any(text[:m.start()].endswith(("−", "(", "-", "+", "$", "€", "£")) for m in numbers)):
        return
    now, prior = _value(a)[0], _value(b)[0]
    change = re.search(r"\b(down|up) from\s*$", between)
    forward = re.fullmatch(r"(fell|declined|dropped|slipped|rose|grew|increased|climbed) from",
                           prefix[_metric_end(prefix, metric):].strip())
    if grouped:
        if (not change or (change[1] == "down") != (now < prior)
                or not _successive_groups(prefix, between[:change.start()], tail, metric, must, change[1])):
            return
    elif forward:
        gap, to, rest = between.rpartition("to")
        if (not to or rest.strip() or not metric <= _terms(prefix)
                or not _date_or_unit(gap) or not _date_or_unit(tail)
                or not _adjacent(tail, gap, rule.period)):
            return
        now, prior = prior, now
        if (forward[1] in {"fell", "declined", "dropped", "slipped"}) != (now < prior):
            return
    elif change:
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
    # A trailing investor action is not a second condition.
    stop = re.sub(r"\s+(?:and|means?)\s+i(?:['’]m out| (?:will |would )?(?:sell|exit))\.?$", "",
                  exits[0].lower())
    if (len(list(_QUANTITY.finditer(stop))) != 1 or
            re.search(r"\b(?:and|unless|not|except|never|consecutive|rolling|only if)\b|n['’]t\b", stop)):
        return
    rule = _test(stop, stop=True)
    if (not rule or rule.count != 1 or rule.year or rule.month or rule.quarter or rule.direction
            or rule.op not in {"<", "<=", ">", ">="}):
        return
    must = conditions[1].lower()
    metric = rule.metric & _terms(must)
    if len(metric) == 1 and metric <= _GROUPS:
        group, = metric
        if (rule.metric != metric or rule.unit != "%"
                or len(sentences(must)) != 1 or _QUANTITY.search(must)
                or re.search(r"\b(?:or|and|unless)\b", must)
                or not re.search(r"\b(?:rate|percentage|share|fraction|percent)\b", must)
                or not re.search(rf"\b(?:for|in) (?:any |any one |one |a |a single )?{group}\.?$", stop)):
            return
    elif len(metric) < 2:
        # A bare limit may refer back to one explicitly named target. Never
        # guess between series or silently bind to a different threshold.
        target = _test(must, stop=False)
        if (rule.metric or not target or len(sentences(must)) != 1 or len(target.metric) < 2
                or len(_QUANTITY.findall(must)) != 1 or re.search(r"\b(?:and|or|unless)\b", must.replace("at or ", ""))
                or target.count != 1 or target.year or target.month or target.quarter or target.direction
                or re.search(r"\b(?:growth|change|rolling|consecutive|average)\b", must)
                or (target.period and rule.period and target.period != rule.period)
                or target.threshold != rule.threshold or target.unit != rule.unit
                or target.op != {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[rule.op]):
            return
        metric = target.metric
        rule = replace(rule, period=rule.period or target.period)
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
        return _pair(matches[0], rule, metric, stop, must)

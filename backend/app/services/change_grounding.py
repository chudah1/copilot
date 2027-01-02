"""Bind comparable growth plans to reported bridges and aligned benchmark series."""
from decimal import Decimal
from fractions import Fraction
import re

from app.services.alert_measurements import Extracted, Measurement, _span, extract_measurement
from app.services.calculation_decision import build_receipt
from app.services.calculation_engine import Amount, Plan, validate_shape
from app.services.calculation_grounding import _period
from app.services.condition_verification import (
    _ANNUAL, _COUNT, _COUNTS, _MONTH, _NAMED_QUARTER, _QUARTER, _YEAR, _terms, _test,
)

_ACQUISITIONS = re.compile(r"\b(?:acqui(?:red|sitions?)|inorganic)\b")
_ADJUSTMENTS = (_ACQUISITIONS, re.compile(r"\b(?:currency|exchange rates?|fx)\b"))
_NEGATIVE = re.compile(r"\bnegative (?:year[ -](?:over|on)[ -]year |yoy )?growth\b")
_EXIT_WORDS = {"exit", "sell", "enough", "sufficient", "adjusted", "reason", "basis", "month"}


def _zero_limit(data, stop, metric):
    """A bare sign is a boundary, not permission to drop other qualifications."""
    sign = _NEGATIVE.search(stop)
    if not sign or data.limit is not None or data.test.operator != "<":
        return False
    rest = _COUNT.sub("", stop[:sign.start()] + " " + stop[sign.end():])
    if re.search(r"[\d%<>]|\b(?:above|below|over|under|more|less)\b", rest):
        return False
    terms = _terms(rest) - _EXIT_WORDS
    return (not terms and "basis" in rest) or bool(terms and terms <= _terms(metric))


def _dates(data, current, prior, facts, text):
    """Check two explicitly dated levels, or a single relative period pair."""
    test = data.test
    a, b = (test.readings[i] for i in (current, prior))
    if not all(_span(r.period, facts[r.fact_id]) for r in (a, b)):
        return None
    now, before = (_period(test.readings[i], data.observations[i], test.cadence) for i in (current, prior))
    if now is None and before == -2 and a.period.lower() in {"calendar year", "fiscal year", "full year"}:
        now = -1
    yoy = re.search(r"\byear[ -](?:on|over)[ -]year\b|\byoy\b", text)
    gap = {"quarter": 4, "month": 12}.get(test.cadence, 1) if yoy else 1
    if now is None or before is None or now - before != gap:
        return None
    if a.fact_id == b.fact_id:
        # Within a two-period sentence the two cited levels must appear in date order.
        source = facts[a.fact_id].lower()
        (p1, v1), (p2, v2) = [(source.find(r.period.strip().lower()), source.find(r.quantity.strip().lower()))
                              for r in (a, b)]
        if min(p1, v1, p2, v2) < 0 or (p1 - p2) * (v1 - v2) <= 0:
            return None
    return now, before


def _spread(data, plan, facts, stop, text, periods):
    """The sign of a positive shortfall is determined by the written condition."""
    if [s.operation for s in plan.steps] != ["change", "change", "points"]:
        return None
    shortfall = re.search(r"\b(?:trails?|lags?|underperforms?|behind)\b", stop)
    if not shortfall or not _span(data.test.metric, stop[:shortfall.start()]):
        return None
    words = {**_COUNTS, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
    normalized = re.sub(r"\b(\w+)(?= percentage points?\b)", lambda m: str(words.get(m[1], m[1])), stop)
    rule = _test(normalized, stop=True)
    if (not rule or rule.unit != "points" or rule.op not in {">", ">="} or rule.count != 1
            or rule.direction != -1 or (data.limit is not None and rule.threshold != data.limit)):
        return None
    i, j = (int(ref[1:]) - 1 for ref in plan.steps[-1].inputs)
    if {i, j} != {0, 1} or any(not ref.startswith("s") for ref in plan.steps[-1].inputs):
        return None
    current, prior, end, start = [int(r[1:]) - 1 for k in (i, j) for r in plan.steps[k].inputs]
    a, b, peer, base = (data.test.readings[k] for k in (current, prior, end, start))
    benchmark = facts[peer.fact_id].lower()
    # The source can name a count by its physical unit rather than by "units".
    subject = _terms(data.test.metric)
    if not (subject & _terms(a.metric) or
            ("unit" in subject and _terms(a.quantity) & _terms(text) and data.observations[current].unit == "number")):
        return None
    if (peer.fact_id != base.fact_id or peer.fact_id == a.fact_id or a.fact_id != b.fact_id
            or data.observations[current].unit != data.observations[end].unit
            or not re.search(r"\b(?:industry|peer|market|index)\b", benchmark)
            or not re.search(r"\b(?:that|same|this) (?:category|segment|market|group|industry)\b", benchmark)
            or not re.search(r"\b(?:industry|peer|market|index)\b", text)
            or _YEAR.search(benchmark) or _MONTH.search(benchmark) or _QUARTER.search(benchmark)
            or re.search(r"\b(?:months?|years?|next|prior|previous|last|earlier)\b", benchmark)
            or not re.search(r"\bfrom\s+" + re.escape(base.quantity.lower()) + r"\s+to\s+"
                             + re.escape(peer.quantity.lower()) + r"(?!\w)", benchmark)
            or not _terms(a.metric) & _terms(text) or a.metric.lower() != b.metric.lower()
            or not _span(a.metric, facts[a.fact_id]) or not _span(peer.metric, benchmark)
            or peer.metric.lower() != base.metric.lower()):
        return None
    dates = _dates(data, current, prior, facts, text)
    if not dates or (rule.period and rule.period != data.test.cadence):
        return None
    periods[current], periods[prior] = periods[end], periods[start] = dates
    return rule.op, rule.threshold, "points", "decrease"


def _adjustment_roles(plan):
    if (plan.steps[-1].operation != "change" or
            any(step.operation != "subtract" for step in plan.steps[:-1]) or len(plan.steps) < 2):
        return None
    current, previous = plan.steps[-1].inputs
    if not previous.startswith("r"):
        return None
    adjustments = []
    while current.startswith("s"):
        current, component = plan.steps[int(current[1:]) - 1].inputs
        if not component.startswith("r"):
            return None
        adjustments.append(int(component[1:]) - 1)
    return int(current[1:]) - 1, int(previous[1:]) - 1, adjustments


def _shared_label(raw, plan, conditions, facts):
    """Prove a dated 'metric … amount versus amount in period' before sharing its label."""
    test = Measurement.model_validate(raw)
    validate_shape(plan, len(test.readings))
    roles = _adjustment_roles(plan)
    if not roles or test.calculation != "change" or test.count != 1 or len(plan.outputs) != 1:
        return None
    new, old, adjustments = roles
    a, b = test.readings[new], test.readings[old]
    source = facts.get(a.fact_id, "")
    if (not source or len(source) > 4000 or a.fact_id != b.fact_id
            or not _YEAR.search(a.period) or not _YEAR.search(b.period)
            or any(not r.quantity.strip() or len(r.quantity) > 120 or len(r.metric) > 200
                   or r.fact_id not in facts for r in test.readings)):
        return None
    subject = re.sub(r"^" + re.escape(b.period) + r"\s+", "", b.metric, flags=re.I)
    if (subject == b.metric or not _terms(subject) or not _terms(subject) <= _terms(test.metric)
            or a.metric.lower() not in {subject.lower(), f"{a.period} {subject}".lower()}):
        return None
    pattern = (r"(?<!\w)" + re.escape(a.period) + r"\s+" + re.escape(subject)
               + r"\s+(?:(?:of|was|were|totaled|totalled)\s+)?" + re.escape(a.quantity)
               + r",?\s+(?:versus|against|compared (?:with|to))\s+" + re.escape(b.quantity)
               + r"\s+(?:in|for)\s+" + re.escape(b.period) + r"(?!\w)")
    if not re.search(pattern, source, re.I) or any(
        not _span(subject, facts[test.readings[i].fact_id]) for i in adjustments
    ):
        return None
    normalized = test.model_dump()
    for i in (new, old):
        normalized["readings"][i]["metric"] = subject
    return extract_measurement(normalized, conditions=conditions, facts=facts)


def _adjusted(data, plan, facts, stop, text, periods):
    roles = _adjustment_roles(plan)
    if not roles:
        return None
    new, old, adjustments = roles
    dates = _dates(data, new, old, facts, text)
    if not dates:
        return None
    periods[new], periods[old] = dates
    a, b = (data.test.readings[i] for i in (new, old))
    if not (_terms(a.metric) & _terms(data.test.metric) and _terms(b.metric)
            and _terms(b.metric) <= _terms(a.quantity + " " + a.metric)):
        return None
    if not re.search(r"\b(?:organic|constant|excluding|stripping out|adjusted|like.for.like)\b", text):
        return None
    required = {role for role in _ADJUSTMENTS if role.search(text)}
    covered = set()
    for i in adjustments:
        r, obs = data.test.readings[i], data.observations[i]
        label = obs.clause
        if (not _span(r.period, facts[r.fact_id]) or not _span(r.metric, label)
                or obs.value < 0 or re.search(r"\b(?:drag|reduced|excluded|excluding|lost|headwind|negative)\b", label)):
            return None
        if periods[i] != periods[new]:
            if periods[i] != -1 or periods[new] < 1 or _YEAR.search(label):
                return None
            periods[i] = periods[new]
        if r.fact_id == a.fact_id:
            if not re.search(re.escape(a.quantity.lower()) + r".*?\b(?:including|of which)\s+" +
                             re.escape(r.quantity.lower()), label):
                return None
        elif not re.search(r"\b(?:attributed|added|boost|contributed|increased|included)\b", label):
            return None
        roles = {role for role in _ADJUSTMENTS if role.search(label)}
        if len(roles) != 1 or covered & roles:
            return None
        covered |= roles
    if not required and re.search(r"\borganic\b", text):
        required.add(_ACQUISITIONS)
    if covered != required:
        return None
    if _zero_limit(data, stop, a.metric):
        return "<", Decimal(0), "%", "level"
    rule = _test(stop, stop=True)
    if (rule and _span(data.test.metric, stop) and rule.direction == -1
            and rule.unit == "%" and rule.op in {">", ">="}
            and rule.count == 1 and rule.threshold == data.limit and rule.op == data.test.operator
            and (not rule.period or rule.period == data.test.cadence)):
        return rule.op, rule.threshold, "%", "decrease"


def resolve_change(data: Extracted | dict, plan: Plan, *, conditions: dict[str, str], facts: dict[str, str]) -> dict | None:
    if not isinstance(data, Extracted):
        try:
            data = _shared_label(data, plan, conditions, facts)
        except ValueError:
            return None
        if data is None:
            return None
    test = data.test
    if (not test.condition_id.startswith("break") or test.count != 1 or test.calculation != "change"
            or not all(o.actual for o in data.observations) or len(plan.outputs) != 1):
        return None
    stop = conditions[test.condition_id]
    definitions = [v for k, v in conditions.items() if k.startswith("must")]
    if len(definitions) != 1:
        return None
    text = (definitions[0] + " " + stop).lower()
    if (_YEAR.search(stop) or _MONTH.search(stop.lower()) or _NAMED_QUARTER.search(stop.lower())
            or (_QUARTER.search(stop.lower()) and test.cadence != "quarter")
            or (_ANNUAL.search(stop.lower()) and test.cadence != "year")
            or (re.search(r"\bmonths?\b", stop, re.I) and test.cadence != "month")
            or re.search(r"\b(?:not|never|unless|consecutive|and|or|provided|except|only if)\b|;", stop, re.I)
            or any(m[1] not in {"one", "1"} for m in _COUNT.finditer(stop.lower()))
            or any(re.search(r"\b(?:projected|forecasts?|estimated|expected|guidance|could|preliminary)\b",
                             facts[r.fact_id], re.I) for r in test.readings)):
        return None
    try:
        validate_shape(plan, len(test.readings))
        periods = [_period(r, o, test.cadence) for r, o in zip(test.readings, data.observations)]
        method = _spread if plan.steps[-1].operation == "points" else _adjusted
        result = method(data, plan, facts, stop.lower(), text, periods)
        if not result:
            return None
        op, limit, unit, kind = result
        amounts = [Amount(Fraction(obs.value), obs.unit, p) for obs, p in zip(data.observations, periods)]
        threshold = f"{limit} percentage points" if unit == "points" else f"{limit}%"
        return build_receipt(plan, amounts, readings=test.readings, facts=facts, condition=stop,
                             operator=op, limit=limit, unit=unit, threshold=threshold, kind=kind)
    except ValueError:
        return None

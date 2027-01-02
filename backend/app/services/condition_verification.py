"""Verify comparable quantities in a claimed breach, never promote a model verdict.

A condition is a predicate on reported values, not on the model's analysis.
Unsupported or ambiguous evidence for a recognised test stays a warning.
"""
from calendar import month_name
from dataclasses import dataclass, replace
from decimal import Decimal
import re
from typing import TYPE_CHECKING, Literal

from app.services.monitoring import OPERATORS
from app.services.alert_calculations import derive, ordered_pair
from app.services.currencies import CURRENCY_CODES, CURRENCY_PATTERN, CURRENCY_SYMBOLS, currency_unit

if TYPE_CHECKING:
    from app.services.alert_measurements import Extracted


_COMPARISONS = {
    "above": ">", "over": ">", "more than": ">", "greater than": ">", "exceed": ">",
    "below": "<", "under": "<", "less than": "<", "fewer than": "<",
    "at least": ">=", "no less than": ">=", "at most": "<=", "no more than": "<=",
    "or more": ">=", "or higher": ">=", "or better": ">=", "or above": ">=",
    "or less": "<=", "or lower": "<=", "or below": "<=",
}
_BEFORE = re.compile(r"(?:\b(" + "|".join(sorted(_COMPARISONS, key=len, reverse=True)) + r")|([<>]=?))\s*(?:that\s+)?$")
_AFTER = re.compile(r"\s*(or (?:more|less|higher|lower|better|above|below))\b")
_QUANTITY_PATTERN = (
    rf"(?<![\w.])(?P<currency>{CURRENCY_PATTERN})?\s*"
    r"(?P<number>[+-]?\d+(?:,\d{3})*(?:\.\d+)?)"
    r"(?i:\s*(?P<unit>percentage points?|percent\b|%|basis points?|bps?\b|million\b|billion\b|thousand\b|x\b"
    r"|crores?\b|lakhs?\b|(?:bn|mn)\b|(?(currency)(?:trillion|[kmb])|(?<=\d)[kmb])\b))?"
)
# The older text checks consume normalized lowercase clauses. Keep case for
# source-bound amounts: "try 10" is not a Turkish lira amount.
_QUANTITY = re.compile(_QUANTITY_PATTERN, re.I)
_SOURCE_QUANTITY = re.compile(_QUANTITY_PATTERN)
_MONEY_BEFORE = re.compile(rf"(?:[{CURRENCY_SYMBOLS}]|\b{CURRENCY_CODES})\s*$")
_MONEY_SUFFIX = re.compile(
    rf"\s*(?:[{CURRENCY_SYMBOLS}]|(?:euro[ -]?)?cents?\b|(?:pence|penny|dollars?|pounds?|euros?|{CURRENCY_CODES})\b)",
    re.I,
)
_SCALE = {"million": 10**6, "billion": 10**9, "thousand": 1000,
          "crore": 10**7, "crores": 10**7, "lakh": 10**5, "lakhs": 10**5,
          "k": 1000, "m": 10**6, "mn": 10**6, "b": 10**9, "bn": 10**9}
# A prefixed money amount can be larger than the supported quote denominators.
_AMOUNT_SCALES = {**_SCALE, "trillion": 10**12}
_UNCONFIRMED = re.compile(
    r"\b(?:guidance|forecasts?|forecasting|guides?|guided|expects?|expected|projects?|projected|"
    r"estimates?|would|could|may(?!\s+\d{1,2}\b)|might|will|targeted|anticipates?|not|never|unlikely)\b|n['’]t\b"
)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_CLAUSE = re.compile(r"\s+(?:and|but|while|whereas)\s+|;\s*")
_ANNUAL = re.compile(r"\b(?:annual(?:ly)?|full[ -]year|(?:fiscal|calendar|per|each) year|(?:for|in|over) (?:the|a) year|year[ -]end|year ended)\b")
_MONTH = re.compile(r"\b(?:" + "|".join(name.lower() for name in month_name if name) + r")\b")
_ORDINALS = ("first", "second", "third", "fourth")
_NAMED_QUARTER = re.compile(r"\bq([1-4])\b|\b(first|second|third|fourth)[ -]quarter\b")
_CONSEQUENCE = re.compile(
    r"(?:,|\band\b)\s*(?:then\s+)?(?:i\b|my\b|we\b|our\b|even\b|whatever\b|regardless of\b|despite\b)"
    r"|\b(?:would|will)\s+(?:change|end|break|invalidate)\s+(?:my|the|our)\b"
)
_QUARTER = re.compile(r"\b(?:q[1-4]|quarters?|quarterly)\b")
_COUNT = re.compile(r"\b(one|two|three|four|five|six|[1-9]\d*)[ -](?:(?:consecutive|successive|straight|back-to-back|adjacent|reported|completed) ){0,2}(quarters?|months?|years?|periods?)\b")
_MULTIPLE_RESULTS = re.compile(
    r"\b(?:[2-9]|\d{2,3}) (?:[a-z-]+ ){0,2}(?:half[ -]years|halves)\b"
    r"|\b(?:after|in|for|during) (?:[2-9]|\d{2,3}) (?:[a-z-]+ ){1,2}(?:quarters|years|months|periods)\b"
)
_COUNTS = {word: i for i, word in enumerate("one two three four five six".split(), 1)}
_DOWN = re.compile(r"\b(?:fall|falls|fell|fallen|down|drop(?:s|ped)?|declin(?:e|ed|es)|decrease[ds]?|shrank)\b")
_UP = re.compile(r"\b(?:rise|rises|rose|up|grow|grew|increase[ds]?|gain(?:ed|s)?)\b")
# Ignore sentence structure, units and time markers when comparing metric descriptions.
_GRAMMAR = frozenset("""
    a about above actual after an and annual another any are as at be before below better billion
    both break breaks by calendar call case come company consecutive could data decline decrease
    do down drop drops each end ending ends even every exceed fall fell fewer final finish firm first
    fiscal five for four fourth from full growth has have higher hit hold holds carrying i if in including
    increase is it keep keeps last least less level longer lower maximum me measure metric goes
    million minimum monthly more most must my need needs new next no now number of on once one only
    or our out over percent percentage period periods point points prior quarter quarterly
    quarters reach remain report reported reporting reports result rise rose row same say second
    settle should single six so stay stays straight sustained tally target than that the there
    these third this three threshold time to total trigger two under was were when whichever will
    with would wrong year years you basis bp bps per trillion
""".split())


def _terms(text: str) -> set[str]:
    return {w.removesuffix("s") if len(w) > 3 else w
            for w in re.findall(r"[a-z]{2,}", text.lower()) if w not in _GRAMMAR}


def _value(match: re.Match) -> tuple[Decimal, str]:
    unit = (match["unit"] or "").lower()
    value = Decimal(match["number"].replace(",", "")) * _AMOUNT_SCALES.get(unit, 1)
    if unit in ("bp", "bps", "basis point", "basis points"):
        return value / 100, "points"
    if unit.startswith("percentage point"):
        return value, "points"
    if unit in ("percent", "%"):
        return value, "%"
    return value, currency_unit(match["currency"]) if match["currency"] else "number"


@dataclass(frozen=True)
class _Test:
    metric: set[str]
    op: str
    threshold: Decimal
    unit: str
    period: str
    count: int
    direction: int
    stop: bool
    year: str | None
    month: str | None
    quarter: int | None
    inherited: bool = False


@dataclass(frozen=True)
class Verification:
    status: Literal["verified", "contradicted", "unknown", "incomplete"]
    decisive: bool

    @property
    def blocks_breach(self) -> bool:
        return self.status in {"contradicted", "incomplete"}


_CONTRADICTED = Verification("contradicted", False)
_INCOMPLETE = Verification("incomplete", False)


def _comparison(text: str, number: re.Match) -> str | None:
    before = _BEFORE.search(text[:number.start()])
    if before:
        key = before[1] or before[2]
        return _COMPARISONS.get(key, key)
    after = _AFTER.match(text[number.end():])
    return _COMPARISONS[after[1]] if after else None


def comparison_kind(prefix: str, word: str) -> str:
    """'Falls below' is a level. 'A fall of over' measures the change itself."""
    prefix = re.sub(r"\bstrictly\s*$", "", prefix)
    if ((word in ("below", "above", "under", "over", "exceed")
         and not re.search(r"\b(?:by|of)\s*$", prefix)) or re.search(r"\bto\s*$", prefix)):
        return "level"
    # The directional verb must govern the comparison. "Gains cover less
    # than" isn't an increase, whereas "grew by less than" is.
    cleaned = re.sub(r"\s+(?:of|by)\s*$", "", prefix.rstrip())
    cleaned = re.sub(r"\s+(?:(year|quarter|month)[ -](?:on|over)[ -]\1|yoy|qoq|mom)$", "", cleaned)
    motion = cleaned.rsplit(" ", 1)[-1]
    decrease = _DOWN.fullmatch(motion) or re.fullmatch(r"contraction|contracts?|contracted", motion)
    increase = _UP.fullmatch(motion) or re.fullmatch(r"expansion|expands?|expanded", motion)
    return "decrease" if decrease else "increase" if increase else "level"


def _test(text: str, *, stop: bool) -> _Test | None:
    text = _CONSEQUENCE.split(text.lower(), maxsplit=1)[0]
    for number in _QUANTITY.finditer(text):
        op = _comparison(text, number)
        if not op:
            continue
        threshold, unit = _value(number)
        count = _COUNT.search(text)
        period = (count[2].rstrip("s") if count else "year" if _ANNUAL.search(text)
                  else "quarter" if _QUARTER.search(text) else "")
        n = (_COUNTS.get(count[1]) or int(count[1])) if count else 1
        change = text[:number.start()]
        before = _BEFORE.search(change)
        kind = comparison_kind(change[:before.start()], before[1] or before[2]) if before else comparison_kind(change, op)
        direction = {"decrease": -1, "increase": 1, "level": 0}[kind]
        if unit == "points" and re.search(r"\b(?:trails?|lags?|behind|underperforms?)\b", change):
            direction = -1
        metric = _terms(re.split(r"\b(?:including|excluding)\b", text)[0])
        year = _YEAR.search(text)
        month = _MONTH.search(text)
        return _Test(metric, op, threshold, unit, period, n, direction, stop,
                     year[0] if year else None, month[0] if month else None, _quarter_number(text))
    return None


def _quarter_number(text: str) -> int | None:
    match = _NAMED_QUARTER.search(text)
    if not match:
        return None
    return int(match[1]) if match[1] else _ORDINALS.index(match[2]) + 1


def _quarter(text: str) -> int | None:
    q = _quarter_number(text)
    if not q:
        return None
    year = _YEAR.search(text)
    return q + (int(year[0]) * 4 if year else 0)


def _observations(rule: _Test, facts: list[str]):
    for sentence in facts:
        text = sentence.lower()
        # A month in a dated result is not the modal verb "may".
        if _UNCONFIRMED.search(re.sub(r"\b(in|for|during|through|of) may\b", r"\1", text)):
            continue
        # A historic comparator is not a second current reading. Only count
        # multiple readings when their periods can be independently identified.
        clauses = re.split(r"\b(?:after|versus|compared (?:with|to)|up from|down from|vs\.?)\b", text)
        if not _QUANTITY.search(clauses[0]):
            clauses = [text]
        if rule.count == 1:
            clauses = clauses[:1]
        for i, group in enumerate(clauses):
            year = _YEAR.search(group)
            if (rule.year and rule.year not in group) or (rule.month and rule.month not in group):
                continue
            if rule.quarter and _quarter_number(group) != rule.quarter:
                continue
            if rule.period == "year" and not (_ANNUAL.search(group) or (year and not _QUARTER.search(group))):
                continue
            if rule.period == "quarter" and not _QUARTER.search(group):
                continue
            if rule.period == "month" and not re.search(r"\bmonths?\b|monthly", group):
                continue
            # A reported net total can follow the gross inputs in separate
            # clauses. Never derive a net value by guessing which to subtract.
            if "net" in rule.metric:
                parts = re.split(r",\s*(?:for|yielding|giving|resulting in)\s+(?:a\s+)?(?=net\b)", group)
                if len(parts) == 2 and "net" not in _terms(parts[0]):
                    total = parts[1]
                    if len(list(_QUANTITY.finditer(total))) == 1:
                        for value in _read_values(rule, total, _terms(parts[0])):
                            period = int(year[0]) if rule.period == "year" and year else _quarter(group)
                            yield period, value, len(rule.metric)
                    continue
            for clause in _CLAUSE.split(group):
                fallback = _terms(clauses[0]) if i and not _terms(clause) else set()
                for value in _read_values(rule, clause, fallback):
                    period = int(year[0]) if rule.period == "year" and year else _quarter(clause)
                    yield period, value, len(rule.metric & (_terms(clause) or fallback))


def _read_values(rule: _Test, clause: str, fallback: set[str]):
    terms = _terms(clause) | fallback
    if "net" in rule.metric and "net" not in terms:
        return
    if rule.inherited and not rule.metric.issubset(terms):
        return
    if not rule.metric or len(terms & rule.metric) < (2 * len(rule.metric) + 2) // 3:
        return
    numbers = [m for m in _QUANTITY.finditer(clause) if _value(m)[1] == rule.unit
               and not (rule.unit == "number" and re.fullmatch(r"(?:19|20)\d\d", m["number"]))]
    if not numbers or (len(numbers) > 1 and not re.search(r"\b(?:from|to)\b", clause)):
        return
    number = numbers[-1] if len(numbers) == 2 and " to " in clause else numbers[0]
    value, _ = _value(number)
    prefix = clause[:number.start()]
    if rule.direction:
        if re.search(r"\bto\s*$", prefix):
            return
        motion = clause if fallback else prefix
        if _DOWN.search(motion):
            value = -abs(value)
        elif not _UP.search(motion) and not number["number"].startswith(("+", "-")):
            return
        value *= rule.direction
    elif rule.unit == "number" and "net" in rule.metric and re.search(r"\bnet\s+\w+\s+of\s*$", prefix):
        # An explicit net count is a level, even if its noun also expresses motion.
        if _DOWN.search(prefix) or re.search(r"\bloss\b", prefix):
            value = -abs(value)
    elif re.search(r"\bby\s*$", prefix) or (
        (_DOWN.search(prefix) or _UP.search(prefix)) and not re.search(r"\bto\s*$", prefix)
        and rule.count == 1
    ):
        return
    yield value


def _verified(rule: _Test, facts: list[str]) -> bool:
    observed = list(_observations(rule, facts))
    if not observed:
        return False

    def violated(value):
        return OPERATORS[rule.op](value, rule.threshold) == rule.stop

    if rule.count == 1:
        # Prefer the most specific attribution; never choose the first
        # number simply because it precedes the actual segment result.
        best = max(score for _, _, score in observed)
        return all(violated(value) for _, value, score in observed if score == best)
    if rule.period not in {"quarter", "year"}:
        return False
    periods = {q for q, _, _ in observed if q is not None}
    return (len(periods) == rule.count and max(periods) - min(periods) == rule.count - 1
            and all(violated(value) for _, value, _ in observed))


def _check_measurement(extracted: "Extracted", tests: dict[str, _Test | None],
                       references: dict[str, str], trigger: str) -> Verification:
    """Compare grounded values. An unknown phrasing is not a failed inequality."""
    test = extracted.test
    rule = tests[test.condition_id]
    stop = test.condition_id.startswith("break")
    unknown = Verification("unknown", stop and trigger == "decisive")
    condition = references[test.condition_id].lower()
    if test.calculation != "direct":
        derived = derive(extracted, condition)
        if derived is None:
            return _INCOMPLETE
        extracted = derived
    observations = extracted.observations
    # A maturity ("after 12 months") is not a run of 12 separate misses.
    required = _COUNT.search(condition)
    if test.calculation == "benchmark" and required and not re.search(
        r"\b(?:consecutive|successive|straight|in a row|back-to-back)\b", condition
    ):
        required = None
        if rule:
            rule = replace(rule, count=1, period="")
    if required and (_COUNTS.get(required[1]) or int(required[1])) > test.count:
        return _INCOMPLETE
    if any(not item.actual for item in observations):
        return _INCOMPLETE
    if any(item.unit != extracted.unit for item in observations):
        return _CONTRADICTED
    # The quote, not the model, determines which side of the boundary counts.
    if rule and (rule.unit != extracted.unit or rule.threshold != extracted.limit):
        return _CONTRADICTED
    if not stop:
        # Don't let the ordinary target replace a separately written stop.
        subject = _terms(test.metric)
        limits = [r for r in tests.values() if r and r.stop and r.unit == extracted.unit
                  and ((subject and subject <= r.metric) or
                       (r.threshold == extracted.limit and (not r.metric or subject & r.metric)))]
        if len(limits) == 1:
            rule = limits[0]
        elif not limits and rule and re.search(
            r"(?:\bnot\b|n['’]t\b)\s+(?:\w+\s+){0,3}$",
            condition.partition(test.threshold.lower())[0].rstrip() + " ",
        ):
            # A negated requirement ("must not decrease by X or more")
            # describes the forbidden outcome, not the acceptable range.
            rule = replace(rule, stop=True)
    if rule:
        if rule.direction and rule.direction != {"level": 0, "increase": 1, "decrease": -1}[test.kind]:
            return _CONTRADICTED
        if rule.period and test.cadence != rule.period and rule.period != "period":
            return _CONTRADICTED
        if rule.count > test.count:
            return _INCOMPLETE
        for obs in observations:
            if (test.calculation != "sum" and rule.period == "year"
                    and _QUARTER.search(obs.clause) and not _ANNUAL.search(obs.clause)):
                return _CONTRADICTED
            if (rule.period == "quarter" and _ANNUAL.search(obs.clause) and not _QUARTER.search(obs.clause)
                    and not (obs.period and re.search(r"\b(?:at|as of|on)\s+" + _MONTH.pattern, obs.clause))):
                return _CONTRADICTED
            if (rule.year and rule.year not in obs.clause or rule.month and rule.month not in obs.clause
                    or rule.quarter and rule.quarter != _quarter_number(obs.clause)):
                return _CONTRADICTED
    if len(observations) < test.count:
        return _INCOMPLETE
    if test.count > 1:
        periods = {item.period for item in observations if item.period is not None}
        if len(periods) != test.count or max(periods) - min(periods) != test.count - 1:
            return _INCOMPLETE
    if extracted.limit is None:
        if test.threshold.lower() in {"negative", "positive"}:
            for obs in observations:
                up, down = _UP.search(obs.clause), _DOWN.search(obs.clause)
                if up and down:
                    return _INCOMPLETE
                signed = -abs(obs.value) if down else obs.value
                if not up and not down and signed > 0 and not re.search(r"\+\d", obs.clause):
                    return _INCOMPLETE
                matches = signed < 0 if test.threshold.lower() == "negative" else signed > 0
                if matches != stop:
                    return _CONTRADICTED
            return Verification("verified", stop and trigger == "decisive")
        # Relative limits have no constant to parse. Compare the two reported
        # levels, not their order in the model response.
        if test.count == 1 and len(observations) == 2:
            pair = ordered_pair(extracted)
            if pair is None:
                return _INCOMPLETE
            current, prior = pair
            if OPERATORS[test.operator](current.value, prior.value) != stop:
                return _CONTRADICTED
            return Verification("verified", stop and trigger == "decisive")
        if len(observations) < 2:
            return _INCOMPLETE
        return unknown
    ambiguous = not rule
    for item in observations:
        value = item.value
        if test.kind != "level" and not extracted.calculated:
            up, down = _UP.search(item.clause), _DOWN.search(item.clause)
            if up and down:
                ambiguous = True
                continue
            if down:
                value = -abs(value)
            if test.kind == "decrease":
                value = -value
        match = OPERATORS[rule.op if rule else test.operator](value, rule.threshold if rule else extracted.limit)
        if match != (rule.stop if rule else stop):
            return _CONTRADICTED
    if ambiguous:
        return unknown
    return Verification("verified", rule.stop and (trigger == "decisive" or rule.count > 1))


def _needs_currency_check(source: str) -> bool:
    """Leave incomplete currency tokens and minor units to the source-bound calculator."""
    for amount in _QUANTITY.finditer(source):
        if (not _SOURCE_QUANTITY.fullmatch(amount[0])
                or _MONEY_SUFFIX.match(source, amount.end())
                or _MONEY_BEFORE.search(source[:amount.start()])
                or (amount["currency"] and _value(amount)[1] != currency_unit(amount["currency"]))):
            return True
    return False


def verify_condition(
    *, references: dict[str, str], cited: list[str], facts: list[str], trigger: str,
    issuer_names: tuple[str | None, ...] = (),
    compiled: dict[str, _Test] | None = None,
    extracted: "Extracted | None" = None,
) -> Verification | None:
    """Return None for qualitative cases; use the stricter rule for the same metric.

    Never require an unrelated exit clause for a separately decisive event.
    Citation IDs are validated by the caller before reaching this point.
    """
    if (any(_needs_currency_check(fact) for fact in facts)
            or any(_needs_currency_check(text) for key, text in references.items()
                   if key in cited or key.startswith("break"))):
        return _INCOMPLETE
    # Only the supplied issuer's possessive is redundant. Never strip
    # arbitrary proper nouns: they can identify a geography or business line.
    original = references
    for name in issuer_names:
        if name and name.strip():
            issuer = re.compile(rf"\b{re.escape(name.strip())}['’]s\s+", re.I)
            references = {key: issuer.sub("", text) for key, text in references.items()}
    tests = {key: compiled.get(key) if compiled is not None and text == original[key]
             else _test(text, stop=key.startswith("break")) for key, text in references.items()}
    if extracted is not None:
        result = _check_measurement(extracted, tests, references, trigger)
        if result.status == "verified" and not result.decisive and trigger == "decisive":
            # A split condition can give the number under "must" and make
            # missing that same test decisive in the investor's exit field.
            source = references[extracted.test.condition_id]
            for key in cited:
                if not key.startswith("break") or tests[key]:
                    continue
                exit_text = references[key].lower()
                if re.search(r"\b(?:not|never|no)\b|n['’]t\b", exit_text):
                    continue
                window = re.search(
                    r"\b(?:sell|exit|out) (?:on|after|for) (?:a |any |one |that |this )?(?:miss|breach) "
                    r"(?:in |for )?(?:(?:a|either|any|one|completed|calendar|fiscal|full) )*(half|quarter|month|year)\b",
                    exit_text,
                )
                if (window and re.search(r"\b" + window[1] + r"\b", source, re.I)
                        and not _QUANTITY.search(exit_text)):
                    return Verification("verified", True)
        return result
    required = [key for key in cited if not key.startswith("break")]
    # Background alone isn't an alternative exit test. A separately cited
    # qualitative condition can still be decisive without a calculation.
    if all(key.startswith("why") for key in cited) and any(
            rule and rule.stop for rule in tests.values()):
        return _INCOMPLETE
    subject = set().union(*(_terms(references[key]) for key in required))
    observed = _terms(" ".join(facts))
    for key, rule in tests.items():
        if not rule and key.startswith("break"):
            text = references[key].lower()
            if (_COUNT.search(text) and _QUANTITY.search(text)
                    and (key in cited or _terms(text) & subject & observed)):
                return _INCOMPLETE
        if not rule or not rule.stop:
            continue
        # Include an omitted, more specific limit only when it describes
        # the same thing as the cited requirement and the reported result.
        if key not in cited and not (rule.metric & subject & observed):
            continue
        # A restatement ("at that deadline", "on that measure") inherits
        # the original scope only for one compatible, cited requirement.
        if not rule.metric or re.search(r"\b(?:that|this|the same)\s+(?:deadline|date|measure|metric|level)\b",
                                        references[key], re.I):
            sources = [tests[k] for k in set(required) if tests[k] and tests[k].metric
                       and tests[k].unit == rule.unit and tests[k].threshold == rule.threshold
                       and (not rule.metric or rule.metric & tests[k].metric)]
            if len(sources) != 1:
                return _INCOMPLETE
            source = sources[0]
            rule = replace(rule, metric=source.metric, period=rule.period or source.period,
                           year=rule.year or source.year, month=rule.month or source.month,
                           quarter=rule.quarter or source.quarter, inherited=True)
        return Verification("verified", trigger == "decisive" or rule.count > 1) if _verified(rule, facts) else _INCOMPLETE
    for key in required:
        rule = tests[key]
        if rule:
            return Verification("verified", False) if _verified(rule, facts) else _INCOMPLETE
    return None

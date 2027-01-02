"""Bind one written exit before an independent reader sees the calculation."""
import re

from app.services.alert_measurements import Measurement, _metric_span, _span
from app.services.calculation_engine import Plan, expression_nodes
from app.services.condition_verification import (
    _AFTER, _BEFORE, _COUNT, _QUANTITY, _comparison, _terms, _test, _value,
)
from app.services.currencies import currency_unit
from app.services.plan_operands import _HALF
from app.services.financial_basis import has_scaled_basis
from app.services.plan_predicate import (
    Predicate, _INVERSE, _linked_exit, _normalize, _require, _single_scope,
)


_REFERENCE = re.compile(r"\b(above|over|under|below) (?:that|this|the same) ([a-z]+)\b")
_ACTION = re.compile(
    r"\b(?:sell|exit|leave|walk away|close (?:the|my) position|(?:i['’]m|i am|we['’]re) out|"
    r"(?:end|break|invalidate)s? (?:my|the|our) (?:case|investment|thesis)|"
    r"change[sd]? my mind|deal[ -]breaker)\b"
)
_QUALIFIER = re.compile(
    r"\b(?:unless|except|only if|provided|subject to|assuming|as long as|but|while|not enough|"
    r"review|reassess|reconsider|revisit|warning|consider|might|may|watch|"
    r"(?:both|several|multiple) (?:quarters|months|years|reports|periods)|"
    r"(?:must|has to) (?:happen|persist|continue|repeat)|\d+ (?:reports|readings|misses|days|weeks)|"
    r"twice|repeatedly|again|in a row|successive|consecutive|straight|back-to-back)\b"
)
_NEGATED_ACTION = re.compile(r"\b(?:refuse|avoid|decline to|rule[sd]? out|no(?! (?:less|more) than))\b")
_EXTRA_CONDITION = re.compile(r"\b(?:must|require[sd]?|needs? to|conditional|contingent|no action|"
                              r"insufficient|until|if|when|on its own|alone)\b")
_MATURITY = re.compile(r"\b(?:after|within|at|by) \d+[ -](?:days?|weeks?|months?|years?)\b")


def _sentence(value: str) -> str:
    # "Over two quarters" describes a span, not a second threshold (> 2).
    return re.sub(r"\bover (?=\d+ (?:quarters|months|years)\b)", "across ", _normalize(value))


def _one_result(text: str, test: Measurement) -> int:
    # A maturity is not a reporting cadence. An aggregate has one result
    # regardless of how many periods it takes to compute it.
    scope = _MATURITY.sub("", text)
    _single_scope(scope, test.cadence)
    scope = re.sub(r"\b(?:fiscal|calendar) (?=(?:year|quarter|month)s\b)", "", scope)
    _require(not _QUALIFIER.search(scope) and len(re.findall(r"\b(?:if|when)\b", scope)) <= 1)
    _require(not any(scope[n.end():].startswith(" times") and not _comparison(scope, n)
                     for n in _QUANTITY.finditer(scope)))
    consequence = re.search(r"\band\b", scope)
    if consequence:
        _require(_ACTION.search(scope, consequence.end()) and not _ACTION.search(scope[:consequence.start()]))
    windows = [m for m in _COUNT.finditer(scope) if int(m[1]) != 1]
    if not windows:
        # The source-period proof requires both constituent quarters for a
        # named half. This is the width of the input, not two separate misses.
        if _HALF.search(scope):
            return 2
        return 1
    _require(len(windows) == 1)
    window = windows[0]
    _require(re.search(r"\b(?:total|combined|aggregate|sum|average|mean|pool\w*)\b", scope)
             or re.fullmatch(r"\d+-(?:year|quarter|month)", window[0]))
    _require(not re.search(r"\b(?:each|every|for|in|during)\b[^.,;]*$", scope[:window.start()]))
    return int(window[1])


def _link(target: str, stop: str, operator: str, quote: str) -> None:
    # A pointer may omit the subject, but cannot add a population, a
    # different unit, or another metric to the cited definition.
    reference = _REFERENCE.search(stop)
    if reference:
        word, label = reference.groups()
        _require(operator == ("<" if word in {"under", "below"} else ">"))
        if label in {"floor", "ceiling"}:
            _require(label == ("floor" if operator == "<" else "ceiling"))
        else:
            # A unit may name its corresponding quantity (e.g. watts → wattage).
            _require(label in {"amount", "threshold", "limit", "level", "figure"}
                     or (label in {"rate", "ratio", "margin", "share"} and _span(label, target))
                     or any(len(unit) >= 3 and label.startswith(unit) for unit in _terms(quote)))
        stop = re.sub(r"\b(i|we)['’]ll\b", r"\1 will", _REFERENCE.sub("", stop))
    subject = _terms(_ACTION.sub("", stop)) - {
        "completed", "closed", "finalized", "settled", "month", "figure", "reading", "value",
        "floor", "ceiling", "limit", "come", "came", "fall", "rise", "time",
    }
    if not reference:
        subject -= {"rate", "share", "ratio", "average", "margin", "shortfall", "cohort"}
    if "net" in subject:
        # The shared linkage proof distinguishes a deduction from "less than".
        _linked_exit(target, stop, operator, quote, any(n["currency"] for n in _QUANTITY.finditer(quote)))
    else:
        _require(subject <= _terms(target))


def _comparison_in(text: str, *, stop: bool):
    """Locate the actual comparison, even if a different quantity has the same value."""
    numbers = [n for n in _QUANTITY.finditer(text) if _comparison(text, n)]
    _require(len(numbers) == 1)
    n = numbers[0]
    _require(not (_BEFORE.search(text[:n.start()]) and _AFTER.match(text[n.end():])))
    rule = _test(text, stop=stop)
    _require(rule and (not n["currency"] or currency_unit(n["currency"]) == rule.unit))
    # "Below 30% of last year's margin" is not a 30% margin floor.
    if rule.unit == "%" and not rule.direction:
        _require(not re.match(r"\s+of (?:the |its )?(?:last|previous|prior|preceding|earlier)\b", text[n.end():]))
    return rule, n


def _names_formula(test, plan, definition, stop, limit, cited, text):
    """The measurement may quote the formula rather than its name in the exit."""
    if not plan or not limit or test.kind != "level":
        return False
    if stop[limit.start():].strip(" .") != _normalize(test.threshold.strip()):
        return False  # A further condition is not part of the quoted limit.
    before = _BEFORE.sub("", stop[:limit.start()]).strip()
    metric = _sentence(test.metric.strip())
    alias = re.fullmatch(r"(?:my|the|our) ([a-z][a-z -]{0,60}) (?:is|means|equals) "
                         + re.escape(metric) + r"[.]?", definition)
    if alias:
        # Keep the alias literal; don't let added scope words change the
        # population. The period verifier separately proves the whole window.
        name = re.compile(r"\b" + re.escape(alias[1]) + r" (?:is|means|equals)\b")
        _require(sum(bool(name.search(v)) for k, v in text.items() if k.startswith("must")) == 1)
        match = re.fullmatch(r"(?:i |we )?(?:will )?(?:sell|exit) (?:if|when|once|as soon as) "
                             r"(?:(?:the|my|our) )?(?:(\d+)-(month|quarter|year) )?"
                             + re.escape(alias[1]) + r" (?:is|falls|rises)", before)
        if not match or not match[1]:
            return bool(match)
        window = rf"\b{match[1]} (?:latest |most recent )?{match[2]}s\b"
        return any(re.search(window, _sentence(v)) for k, v in cited.items() if k.startswith("must"))

    # A named pooled rate has to be the numerator of the cited ratio in
    # each group, not a neighbouring column or a deduction.
    pointer = re.search(r"\b(?:that|this) pooled ([a-z-]+) (?:rate|share) (?:is|falls|rises)$", before)
    pools = [v for k, v in cited.items() if k.startswith("must") and re.search(r"\bpool\b", v, re.I)]
    if not (pointer and plan.steps[-1].operation == "percentage" and len(pools) == 1
            and re.fullmatch(r"(?:i |we )?divide (?:the )?" + re.escape(metric) + r"[.]?", definition)
            and " by " in metric):
        return False
    scope = _terms(_ACTION.sub("", before[:pointer.start()])) - {"published", "where"}
    if not scope <= _terms(pools[0]):
        return False
    subject = pointer[1]
    plural = subject[:-1] + "ies" if subject.endswith("y") else subject + "s"
    top = expression_nodes(plan.steps, len(test.readings))[plan.steps[-1].inputs[0]]
    if top[0] != "sum":
        return False
    positive = [ref for sign, (ref, _) in top[1] if sign > 0]
    return len(positive) >= 2 and all(
        ref.startswith("r") and any(_span(word, test.readings[int(ref[1:]) - 1].metric)
                                    for word in (subject, plural)) for ref in positive)


def bind_exit(test: Measurement, conditions: dict[str, str], cited: dict[str, str],
              *, plan: Plan | None = None) -> Predicate:
    """Return the investor's operator, direction and limit, never a model-supplied inverse."""
    _require(test.condition_id in cited and test.condition_id.startswith(("must", "break")))
    _require(all(conditions.get(k) == v for k, v in cited.items()))
    _require(0 < len(test.threshold) <= 160)
    text = {k: _sentence(v) for k, v in conditions.items() if k.startswith(("must", "break"))}
    _require(not any(re.search(r"\b(?:only if|only counts? if|unless|twice|in a row|"
                               r"repeatedly|subject to|provided that)\b", sentence)
                     for key, sentence in text.items() if key.startswith("must")))
    exits = []
    for key, sentence in text.items():
        if key.startswith("break"):
            if _test(sentence, stop=True) or _REFERENCE.search(sentence):
                exits.append(key)
            else:
                _require(not (_ACTION.search(sentence) or _QUALIFIER.search(sentence)
                              or _EXTRA_CONDITION.search(sentence)))
    _require(len(exits) == 1 and exits[0] in cited)
    exit_id = exits[0]
    stop = text[exit_id]
    # A waived contingency isn't an extra obligation. Never discard another
    # comparison, even when it follows a consequence or a comma.
    reference = _REFERENCE.findall(stop)
    if reference:
        _require(len(reference) == 1 and not any(_comparison(stop, n) for n in _QUANTITY.finditer(stop)))
        explicit, number = None, None
    else:
        explicit, number = _comparison_in(stop, stop=True)
    clause, *waiver = re.split(r",\s*(?:regardless of|even if|whatever)\b", cited[exit_id], maxsplit=1, flags=re.I)
    if waiver:
        tail = _sentence(waiver[0])
        _require(not (_ACTION.search(tail) or _QUALIFIER.search(tail) or _EXTRA_CONDITION.search(tail)
                      or re.search(r"[,;]|\b(?:and|or)\b", tail)))
    stop = _sentence(clause)
    _require(_ACTION.search(stop) and not _NEGATED_ACTION.search(stop))
    _require(number.end() <= len(stop) if number else _REFERENCE.search(stop))
    width = _one_result(stop, test)

    definitions = [k for k in cited if k.startswith("must")]
    sources = {exit_id: clause, **{k: cited[k] for k in definitions}}
    metric_ids = [k for k, v in sources.items() if _span(test.metric, v) or _metric_span(test, v)]
    _require(metric_ids)
    target = test.condition_id.startswith("must")
    targets = [k for k, v in text.items() if k.startswith("must") and _test(v, stop=False)]
    # A metric and its limit can be quoted from different sentences. Only
    # reconnect them when both were cited, the definition names this metric
    # and the sole exit explicitly refers back to it. Never replace a target.
    limit_id = test.condition_id
    if target and not targets and test.condition_id in metric_ids and explicit:
        _require(_span(test.threshold, clause) and not _span(test.threshold, cited[test.condition_id]))
        _require(re.search(r"\b(?:that|this|same) (?:basis|measure|metric|rate|ratio|share)\b", stop))
        limit_id = exit_id
        target = False
    source = text[limit_id]
    if not target:
        _require(limit_id == exit_id and explicit and explicit.op == test.operator)
    if target or (exit_id not in metric_ids and targets):
        _require(len(targets) == 1 and targets[0] in cited and (not target or targets[0] == test.condition_id))
        goal = text[targets[0]]
        _require(targets[0] in metric_ids or not _terms(_QUANTITY.sub("", goal)))
        width = max(width, _one_result(goal, test))
        rule, limit = _comparison_in(goal, stop=False)
        if target:
            number = limit
        operator = _INVERSE[rule.op]
        _require(test.operator == rule.op or explicit and test.operator == operator)
        if explicit:
            _require((explicit.op, explicit.threshold, explicit.unit, explicit.direction) ==
                     (operator, rule.threshold, rule.unit, rule.direction))
    else:
        rule, operator = explicit, explicit.op
    _require(_span(test.threshold, cited[limit_id]))
    quote = _normalize(test.threshold.strip())
    amounts = list(_QUANTITY.finditer(quote))
    # A second figure is permitted only as a per-unit basis. The calculation
    # must separately prove the denominator from the written definition.
    _require(len(amounts) == 1 or (len(amounts) == 2 and has_scaled_basis(quote)
             and quote[amounts[0].end():amounts[1].start()].strip() == "per"))
    _require(_value(amounts[0]) == (rule.threshold, rule.unit))
    offset = number.start("number") - amounts[0].start("number")
    _require(offset >= 0 and source.startswith(quote, offset) and offset + len(quote) >= number.end())
    if target or exit_id not in metric_ids:
        if not targets:
            # A pointer must refer to one definition, not the union of
            # different metrics that happen to share a unit.
            _require(len(metric_ids) == 1)
            _require(not any(re.search(r"\b(?:measure|define|calculate|means|equals|divide|divided by|ratio of)\b", v)
                             for k, v in text.items() if k.startswith("must") and k not in metric_ids))
            definitions = metric_ids
        definition = " ".join(text[k] for k in definitions)
        if targets or not _names_formula(test, plan, definition, stop, number, cited, text):
            _require(target or re.search(r"\b(?:that|this|same)\b", stop))
            _link(definition, stop, operator, quote)
    kind = {-1: "decrease", 0: "level", 1: "increase"}[rule.direction]
    _require(test.kind == kind and test.count in {1, width})
    unit = rule.unit
    if kind == "level" and re.search(r"(?<![a-z])(?:basis points?|bps?)\b", number[0]):
        unit = "%"
    definition = " ".join(conditions[k] for k in text)
    return Predicate(cited[exit_id], operator, rule.threshold, unit, test.threshold,
                     kind, test.cadence, 1, definition)

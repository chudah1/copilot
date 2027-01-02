"""Single-window ratios whose operands play different roles within a reporting period."""
import re
from calendar import month_name, monthrange
from dataclasses import replace

from app.services.alert_measurements import Extracted, _span
from app.services.calculation_decision import build_receipt
from app.services.calculation_engine import Plan, validate_shape
from app.services.calculation_grounding import _amounts, _exit_rule
from app.services.condition_verification import _QUANTITY, _YEAR, _terms, _test


def _roles(plan, size):
    """Map references to (gross or retained, deduction, base), independent of reading order."""
    validate_shape(plan, size)
    ops = [s.operation for s in plan.steps]
    if ops == ["percentage"] and size == 2:
        top, base = plan.steps[0].inputs
        refs = (top, base)
    elif ops == ["subtract", "percentage"] and size == 3 and plan.steps[1].inputs[0] == "s1":
        refs = (*plan.steps[0].inputs, plan.steps[1].inputs[1])
    else:
        raise ValueError("Not a net or cohort share")
    return [int(ref[1:]) - 1 for ref in refs]


def _tagged(readings, facts):
    """Bind each role to its *position* in the source, not a model-selected label."""
    texts = {r.fact_id: facts[r.fact_id].lower() for r in readings}
    if any("@" in text for text in texts.values()):
        raise ValueError("Unexpected source marker")
    for r, role in zip(readings, ("gross", "offset", "base") if len(readings) == 3 else ("kept", "base")):
        value = _QUANTITY.search(r.quantity.lower())
        if not value:
            raise ValueError("Missing value")
        amount = re.escape(value[0].strip())
        tagged, count = re.subn(r"(?<![\w.,])" + amount + r"(?!\w|[.,]\d)", f"@{role}", texts[r.fact_id])
        if count != 1:
            raise ValueError("Ambiguous reference")
        texts[r.fact_id] = tagged
    return " ".join(texts[k] for k in facts if k in texts)


def _retention(stop, source, readings):
    # Only members of the opening cohort count; new additions cannot be the numerator.
    scope = re.search(r"\bretention (?:in|for|at) (.+?) (?=falls?|drops?|slips?|is|below|under|at)", stop)
    opening = re.search(r"(?:@base ([a-z ]{1,45}) at (?:the )?(?:start|beginning|opening) of (?:the )?year"
                        r"|(?:started|began|opened) (?:the )?year with @base ([a-z ]{1,45}))[,;] ", source)
    if not opening or not (scope and _span(scope[1], source[:opening.start()])):
        return False
    unit = _terms(opening[1] or opening[2])
    return (readings[0].fact_id == readings[1].fact_id and unit & _terms(readings[1].metric)
            and (unit & _terms(stop) or _terms(source[:opening.start()]) & (_terms(stop) - _terms(scope[1])))
            and re.match(r"(?:@kept of (?:these|those|them)|of (?:which|whom) @kept) "
                         r"(?:still |remained |were )?(?:active|subscribed|retained|renewed)"
                         r" (?:at|by|through) (?:the )?year[ -]end\b", source[opening.end():]))


def _commitments(condition, source):
    # Binding cover is signed volume less *included* optional volume, not options on top.
    return (re.search(r"\b(?:binding|signed|firm)\b", condition)
            and re.search(r"\b(?:minimums?|commitments?|committed)\b", condition)
            and re.search(r"\b(?:plan|planned|scheduled)\b", condition)
            and re.search(r"@base (?P<unit>[a-z]+)\b[^,;.\d]{0,65}\b(?:scheduled|planned) for (?:next|this) year,"
                          r"[^,;.\d]{0,40}\b(?:signed|contracted) for @gross (?P=unit)[, ]+(?:including|of which) "
                          r"@offset (?P=unit) (?:\w+ (?:can|may) (?:decline|cancel) without penalty"
                          r"|(?:are |were )?(?:optional|cancellable)|at [a-z]+ option)", source))


def _net_share(condition, source):
    # A balance at close is not an average, and recoveries reduce gross losses only once.
    ratio = re.search(r"\bnet (.+?) (?:as a (?:share|percentage) of|divided by) average (.+?)(?:[.,;]|$)", condition)
    if not ratio or not re.search(r"\b(?:fiscal|calendar|full)[ -]year\b", source):
        return False
    gross = re.search(r"@gross (?:in |of )?([^,.;]+?) and @offset (?:of |in )?recoveries"
                      r"(?: (?:on|from) (?:that|this|the same) (?:book|portfolio|pool|cohort))?(?=[.;]|$)", source)
    base = re.search(r"(?:^|[.;] )([a-z ]{1,80}) averaged @base (?:during|over|for) (?:the )?year\b", source)
    if not gross or not base or not re.search(r"\b(?:losses|charge[ -]?offs?|write[ -]?offs?)\b", gross[1]):
        return False
    # "Those loans" can inherit a book only from the named losses in this report.
    reference = _terms(base[1]) - {"those", "these"}
    denominator = _terms(ratio[2]) - {"outstanding"}
    numerator = condition[:ratio.start()] + ratio[1]
    return (reference and denominator and numerator.endswith(gross[1]) and _terms(ratio[1]) <= _terms(gross[1])
            and "net" not in _terms(gross[1])
            and (reference == denominator or
                 (base[1].startswith(("those ", "these ")) and reference <= denominator <= _terms(gross[1]))))


def _opening_share(condition, source):
    # Verify both dates against the same completed quarter and both movements against
    # the written subtraction; never use a closing balance as the opening denominator.
    window = re.search(r"\bquarter ended ([a-z]+) (\d{1,2}), (\d{4})\b", source)
    if not window or window[1].title() not in month_name:
        return False
    end = list(month_name).index(window[1].title())
    if end < 3 or int(window[2]) != monthrange(int(window[3]), end)[1]:
        return False
    start = month_name[end - 2].lower()
    flow = re.search(r"(\w+) @gross (\w+) during the quarter and (\w+)(?: \w+){0,3} @offset "
                     r"(?:of those )?(\w+) (?:before|by) " + window[1] + " " + window[2] + r"\b", source)
    if not flow or flow[2] != flow[4]:
        return False
    parts = re.split(r"\b(?:less|minus)\b", condition)
    if len(parts) != 2:
        return False
    left, right = parts
    return (_span(flow[1], left) and _span(flow[3], right) and _span(flow[2], left) and _span(flow[2], right)
            and any(re.search(r"\b" + name + r" of @base " + flow[2] + r" on " + start + r" 1\b", source)
                    for name in re.findall(r"\bopening (\w+)", right)))


def resolve_ratio(data: Extracted, plan: Plan, *, conditions: dict[str, str], facts: dict[str, str]) -> dict | None:
    """Check single-period role-specific proofs only after ordinary verification fails."""
    test = data.test
    if test.kind != "level" or test.count != 1 or data.unit != "%" or data.limit is None:
        return None
    compiled = {k: _test(v, stop=k.startswith("break")) for k, v in conditions.items()}
    key = _exit_rule(data, conditions, compiled)
    rule, stop = compiled[key], conditions[key]
    if (not rule or rule.unit != "%" or rule.threshold != data.limit or rule.count != 1
            or rule.direction or rule.month or rule.year or rule.quarter
            or (rule.period and rule.period != test.cadence)
            or (key == test.condition_id and rule.op != test.operator)):
        return None
    amounts = _amounts(data, facts)
    idx = _roles(plan, len(amounts))
    readings = [test.readings[i] for i in idx]
    source = _tagged(readings, facts)
    if (len(set(_YEAR.findall(source))) > 1 or len({a.period for a in amounts if a.period is not None}) > 1
            or any(a.value < 0 or a.unit in {"%", "points"} for a in amounts)
            or re.search(r"\b(?:previous|prior|earlier|last|forecast|estimate|projected|preliminary)\b", source)):
        return None
    definitions = [v.lower() for k, v in conditions.items() if k.startswith("must")]
    definition = definitions[0] if len(definitions) == 1 else ""
    stop_text = stop.lower()
    if len(idx) == 2:
        proven = (test.cadence == "year" and amounts[idx[0]].value <= amounts[idx[1]].value
                  and amounts[idx[0]].unit == "number" and _retention(stop_text, source, readings))
    elif amounts[idx[0]].value < amounts[idx[1]].value:
        return None
    elif test.cadence == "quarter":
        proven = (_opening_share(definition, source)
                  and re.search(r"\b(?:that|this|same) (?:net )?(?:basis|measure|ratio|rate)\b", stop_text))
    else:
        proven = test.cadence == "year" and (
            _commitments(stop_text, source)
            or (re.search(r"\b(?:that|this|same) (?:measure|metric|ratio)\b", stop_text)
                and _net_share(definition, source))
        )
    if not proven:
        return None
    return build_receipt(plan, [replace(a, period=None) for a in amounts], readings=test.readings,
                         facts=facts, condition=stop, operator=rule.op, threshold=test.threshold,
                         limit=data.limit, unit="%")

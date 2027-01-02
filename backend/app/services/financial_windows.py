"""Prove reporting windows over an already source-bound financial table."""
from collections import defaultdict
import re

from app.services.alert_measurements import Measurement
from app.services.currencies import CURRENCIES
from app.services.calculation_engine import Plan, expression_nodes, validate_shape
from app.services.calculation_grounding import _NON_ADDITIVE
from app.services.calculation_periods import source_periods
from app.services.condition_verification import _MONTH, _NAMED_QUARTER
from app.services.plan_operands import Operand, normalize_numbers
from app.services.plan_predicate import Predicate


_TRAILING = re.compile(r"\b(?:ttm|ltm|(?:trailing|rolling) (?:1[ -])?year|"
                       r"(?:latest|last|past|trailing|rolling|most recent) "
                       r"(?:12[ -]months?|4[ -]quarters?))\b")
_INTERIM = re.compile(r"(?:(h1|first half|first quarter|q1|first (\d+) months?) (?:of )?)?")
_YEAR = re.compile(r"(?:the )?(?:(last|prior|previous|that same|same|that|current|new|this) )?"
                   r"(?:full )?(?:(?:(fiscal|calendar) )?year|(fy|cy))? *((?:19|20)\d{2})?")
_STOCK = re.compile(r"\b(?:cash|market value|on hand|outstanding|inventory|assets?|liabilities|"
                    r"equity|debt|receivables?|payables?|backlog|deposits?|headcount)\b")
_MOVEMENT = re.compile(r"\b(?:changes?|increases?|decreases?|movements?|payments?|purchases?|flows?|"
                       r"from operations|receipts?)\b")


def _require(check):
    if not check:
        raise ValueError("Unproven financial reporting window")


def _period(label, previous):
    text = normalize_numbers(label.lower().replace("-", " ")).strip()
    interim = _INTERIM.match(text)
    months = int(interim[2]) if interim[2] else {
        None: 12, "h1": 6, "first half": 6, "first quarter": 3, "q1": 3,
    }[interim[1]]
    match = _YEAR.fullmatch(text[interim.end():])
    _require(match and (not interim[1] or 0 < months < 12))
    relative, calendar, code, year = match.groups()
    _require(bool(relative) != bool(year))
    _require((interim[1] and year) or code or "year" in text)
    if relative in {"that same", "same", "that"}:
        _require(interim[1] and previous == 0)
    basis = calendar or {"fy": "fiscal", "cy": "calendar"}.get(code)
    index = int(year) if year else int(relative in {"this", "new", "current"})
    return index, months, basis


def _check_terms(node, cells):
    # Work on the same canonical signed expression as the independent reader.
    # A deduction can reverse the signs of a whole column, not just one row.
    op, args = node
    _require(op == "sum")
    by_metric = defaultdict(list)
    for sign, (ref, _) in args:
        _require(ref in cells)
        metric, direction = cells[ref]
        by_metric[metric].append(sign * direction)
    _require(all(len(signs) == 3 and len(set(signs)) == 1 for signs in by_metric.values()))


def table_periods(test: Measurement, rule: Predicate, operands: list[Operand],
                  facts: dict[str, str], plan: Plan) -> list[int | None]:
    """An annual flow at an interim date is prior FY – prior YTD + latest YTD."""
    definition = normalize_numbers(rule.text.lower())
    rolling = _TRAILING.search(definition)
    if not rolling:
        return source_periods(test, rule, operands, facts, plan)
    _require(rule.kind == "level" and rule.count == 1 and len(test.readings) == len(operands))
    scope = definition[:rolling.start()] + definition[rolling.end():]
    _require(not (_TRAILING.search(scope) or _MONTH.search(scope) or _NAMED_QUARTER.search(scope)
                  or re.search(r"\b(?:\d+[ -](?:months?|quarters?|years?)|(?:19|20)\d{2}|year[ -]end|"
                               r"second half|h2|last|previous|prior|not|instead|excluding periods?)\b", scope)))
    _require(len(plan.outputs) == 1)
    validate_shape(plan, len(operands), independent=True)
    # A relative heading ("that same year") depends on the preceding row,
    # never on the order in which the model chose to cite the cells.
    rows, previous = {}, None
    used_rows = {r.fact_id for r in test.readings}
    for key, fact in facts.items():
        if key in used_rows:
            rows[key] = _period(fact.partition(":")[0], previous)
            previous = rows[key][0]
    _require(len(rows) == 3 and len({basis for _, _, basis in rows.values() if basis}) <= 1)
    (prior, length, _), (annual, full, _), (current, latest, _) = sorted(rows.values(), key=lambda x: x[:2])
    _require(prior == annual == current - 1 and full == 12 and length == latest < full)
    if re.search(r"\b(?:half[ -]year|first half|semiannual|h1)\b", scope):
        _require(length == 6)
    cells, used = {}, set()
    for i, (reading, amount) in enumerate(zip(test.readings, operands, strict=True), 1):
        _require(reading.status == "actual" and amount.unit in CURRENCIES)
        header, sep, _ = facts.get(reading.fact_id, "").partition(":")
        _require(sep and header.strip().lower() == reading.period.strip().lower())
        metric = reading.metric.strip().lower()
        _require(metric and not _NON_ADDITIVE.search(metric) and not re.search(r"\b(?:per|as of|closing|opening)\b", metric)
                 and (not _STOCK.search(metric) or _MOVEMENT.search(metric)))
        key = (reading.fact_id, metric)
        _require(key not in used)
        used.add(key)
        cells[f"r{i}"] = metric, -1 if rows[reading.fact_id][:2] == (prior, length) else 1
    result = expression_nodes(plan.steps, len(operands))[plan.outputs[0]]
    for group in (result[1] if result[0] in {"percentage", "divide"} else [result]):
        _check_terms(group, cells)
    return [current if current > 1 else None] * len(operands)

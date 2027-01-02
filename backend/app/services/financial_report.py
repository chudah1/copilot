"""One source of truth for figures, dates and quoted evidence used in a calculation."""
from dataclasses import dataclass
import re

from app.services.alert_measurements import Measurement, Reading, _span
from app.services.currencies import CURRENCIES
from app.services.calculation_engine import Amount, Plan
from app.services.calculation_periods import source_periods
from app.services.condition_verification import _NAMED_QUARTER
from app.services.financial_basis import has_scaled_basis
from app.services.financial_tables import bind_table, detect_table
from app.services.financial_windows import table_periods
from app.services.plan_operands import Operand, locate_operand, require_reported
from app.services.plan_predicate import Predicate


@dataclass(frozen=True)
class FinancialReport:
    readings: list[Reading]
    operands: list[Operand]
    amounts: list[Amount]
    quotes: dict[str, str]
    table: bool


def needs_report(facts, conditions):
    """Prevent a malformed statement or scaled price from falling back to a bare number."""
    return detect_table(facts) or any(has_scaled_basis(text) for key, text in conditions.items()
                                      if key.startswith(("must", "break")))


def _require(ok):
    if not ok:
        raise ValueError("Unproven financial observation")


def _included_credit(source, entries, plan, cited):
    """A disclosed amount inside a reported total may be removed, never counted as realized."""
    _require(len(entries) == 2)
    (i, base, total), (j, credit, part) = sorted(entries, key=lambda e: e[2].start)
    _require(base.status == "actual" and credit.status != "forecast" and
             total.unit in CURRENCIES and total.unit == part.unit and 0 < part.value <= total.value)
    _require(re.fullmatch(r"\s+included\s+", source[total.end:part.start], re.I))
    require_reported(source[:part.end])
    tail = source[part.end:].lower()
    label = re.fullmatch(r"\s+of projected ([a-z -]+?)(?: (?:that|which) (?:had|have) yet to be realized)?[.]?", tail)
    _require(label and _span(credit.metric, tail) and _span(base.metric, source[:total.start]))
    _require(not re.search(r"\b(?:which|that|but|and|or)\b", label[1]))
    # "Included" alone doesn't determine the sign of an expense.
    _require(re.search(r"\b(?:credits?|savings|rebates?|benefits?|gains?)$", label[1]))
    require_reported(tail.replace("projected", "", 1))
    # Scope comes from the written exclusion, not merely a shared word
    # elsewhere in the report. A narrower exclusion cannot remove a larger credit.
    metric = re.sub(r"^(?:annual|full[ -]year|quarterly) ", "", base.metric.lower().strip())
    _require(metric and re.fullmatch(r"[a-z][a-z -]*", metric))
    pattern = re.compile(r"\b" + re.escape(metric) + r" (?:after )?(?:excluding|without|removing|stripping out|less|minus) "
                         r"(?:(?:any |the )?credit for )?(?:projected |future )?([a-z -]+?)"
                         r"(?= still to come| divided by|[,.;]|$)")
    exclusions = [name for key, text in cited.items() if key.startswith(("must", "break"))
                  for name in pattern.findall(text.lower())]
    _require(len(exclusions) == 1 and (" " + label[1]).endswith(" " + exclusions[0]))
    pair = [f"r{i}", f"r{j}"]
    uses = [step for step in plan.steps if set(step.inputs).intersection(pair)]
    _require(len(uses) == 1 and uses[0].operation == "subtract" and uses[0].inputs == pair)


def _reported_label(reading, readings, observed, cited):
    """Bind a repeated subtotal shortened in a later period to its local label."""
    label = reading.metric.strip().lower()
    short = label.partition(" ")[0]
    if (short == label or not re.fullmatch(r"[a-z]+(?:-[a-z]+)+", short) or not reading.period
            or not any(_span(label, s) for k, s in cited.items() if k.startswith("must"))):
        return reading
    source = observed[reading.fact_id]
    if _span(label, source) or not _span(short, source):
        return reading
    # The shortened modifier must stand alone after the amount, not
    # introduce a different noun. Require the same parent subtotal.
    def parent(r, name):
        return re.search(r"\bof ([a-z-]+(?: [a-z-]+){0,5}),? including " + re.escape(r.quantity.strip()) +
                         r" (?:of )?" + re.escape(name) + r"(?=[,.;]|$)", observed[r.fact_id], re.I)

    local = parent(reading, short)
    others = [r for r in readings if r.fact_id != reading.fact_id and r.fact_id in observed
              and _span(short, r.metric)]
    _require(local and len(others) == 1)
    other = others[0]
    _require(other.metric.strip().lower() == label and other.period and
             other.period.lower() != reading.period.lower())
    full = parent(other, label)
    _require(full and (full[1].lower() == local[1].lower()
                       or (full[1].lower().endswith(" " + local[1].lower())
                           and any(_span(full[1], s) for k, s in cited.items() if k.startswith("must")))))
    # Keep the actual words from this citation on the public receipt.
    return reading.model_copy(update={"metric": short})


def _prose(test, cited, facts, observed, plan):
    by_fact, seen, operands, readings = {}, set(), [], list(test.readings)
    for i, reading in enumerate(readings, 1):
        key = reading.fact_id
        _require(key in observed and observed[key] == facts.get(key))
        reading = readings[i - 1] = _reported_label(reading, test.readings, observed, cited)
        op = locate_operand(reading, facts[key], independent=True)
        # A reported period may head a clause with separate opening and closing
        # amounts. Keep only the literal date after proving both pieces locally.
        if test.kind != "level" and reading.period and not _span(reading.period, facts[key]):
            split = re.fullmatch(r"(.+?) ((?:opened|closed|finished|ended) (?:with|at))",
                                 reading.period, re.I)
            if split:
                date, movement = split.groups()
                before = facts[key][:op.start].rstrip()
                _require(_NAMED_QUARTER.search(date.lower()) and _span(date, before)
                         and re.search(r"\b" + re.escape(movement) + r"$", before, re.I))
                reading = readings[i - 1] = reading.model_copy(update={"period": date})
        _require((facts[key], op.start) not in seen)
        seen.add((facts[key], op.start))
        by_fact.setdefault(key, []).append((i, reading, op))
        operands.append(op)
    for key, source in facts.items():
        entries = by_fact.get(key, [])
        if re.search(r"\bprojected\b", source, re.I):
            _included_credit(source, entries, plan, cited)
            for i, r, _ in entries:
                # The amount included in the report is actual, not its projected benefit.
                readings[i - 1] = r.model_copy(update={"status": "actual"})
        else:
            require_reported(source)
    return test.model_copy(update={"readings": readings}), operands


def extract_report(test: Measurement, rule: Predicate, facts: dict[str, str],
                   observed: dict[str, str], plan: Plan, cited: dict[str, str]) -> FinancialReport:
    table = detect_table(facts)
    if table:
        operands, quotes = bind_table(test, facts, observed)
        periods = table_periods(test, rule, operands, facts, plan)
    else:
        test, operands = _prose(test, cited, facts, observed, plan)
        quotes = facts
        periods = source_periods(test, rule, operands, facts, plan)
    if (len({op.unit for op in operands if op.unit in CURRENCIES}) > 1
            or any(op.value < 0 or (op.unit == "%" and op.value > 100) for op in operands)):
        raise ValueError("Invalid financial amounts or mixed currencies")
    readings = [r.model_copy(update={"quantity": facts[r.fact_id][op.start:op.end]})
                for r, op in zip(test.readings, operands, strict=True)]
    amounts = [Amount(op.value, op.unit, period) for op, period in zip(operands, periods, strict=True)]
    return FinancialReport(readings, operands, amounts, quotes, table)

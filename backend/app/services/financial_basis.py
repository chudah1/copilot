"""Resolve written quote bases without giving the model arbitrary multipliers."""
import re

from app.schemas.calculation import COUNT_SCALES
from app.services.calculation_engine import Amount, Plan
from app.services.currencies import CURRENCIES, currency_unit
from app.services.condition_verification import _QUANTITY, _SCALE, _value
from app.services.plan_predicate import Predicate


# Route malformed and unsupported bases here too: they cannot safely be
# interpreted as unscaled ratios. Ordinary prices per item are not affected.
_PER = re.compile(
    r"\bper\s+(?=[^\w\s]|\d|[a-z]{3}\s*\d|(?:\w+\s+)?(?:hundred|thousand|million|billion|trillion)\w*\b)",
    re.I,
)


def has_scaled_basis(text: str) -> bool:
    return bool(_PER.search(text))


_COUNT_BASES = {label: n for n, name in COUNT_SCALES.items() for label in (name, str(n), f"{n:,}")}
_COUNT_SCALE = re.compile(r"(?:" + "|".join(sorted(_COUNT_BASES, key=len, reverse=True))
                          + r")(?![\w-]|[.,]\d|\s+(?:hundred|thousand|million|billion)\b)", re.I)


def count_basis(limit, written, facts, *, audit_scope: bool = False) -> tuple[int, str]:
    """Only an explicit, consistent count scale attached to this particular limit."""
    text = written[limit.key]
    suffix = re.match(r"\s+((?:[a-z-]+\s+){0,2})per\s+", text[limit.end:], re.I)
    if limit.unit != "number" or not suffix:
        raise ValueError("Missing count basis")
    scale = _COUNT_SCALE.match(text, limit.end + suffix.end())
    if (not scale or len(_PER.findall(text)) != 1
            or not (audit_scope and re.match(r"\s+[a-z]", text[scale.end():], re.I))
            and not re.match(r"(?:[.,;!?]?$|\s+(?:in|for|during|over|at|would|is)\b)", text[scale.end():], re.I)):
        raise ValueError("Ambiguous count basis")
    value = _COUNT_BASES[scale[0].lower()]
    for key, sentence in written.items():
        if key.startswith(("break", "must")):
            for marker in _PER.finditer(sentence):
                other = _COUNT_SCALE.match(sentence, marker.end())
                if not other or _COUNT_BASES[other[0].lower()] != value:
                    raise ValueError("Conflicting count bases")
    if any(re.search(r"\b(?:per|each|every|apiece)\b|/", s, re.I) for s in facts.values()):
        raise ValueError("Expected totals, not reported rates")
    return value, f"{suffix[1]}per {COUNT_SCALES[value]}".lower()


def _require(ok):
    if not ok:
        raise ValueError("Unverified monetary quote basis")


def _basis_at(text, start, unit):
    # The shorthand in "£3 per thousand" cannot itself establish whether
    # the denominator is pounds, customers or something else.
    short = re.match(r"(?:thousand|million|billion)\b", text[start:])
    if short:
        tail = text[start + short.end():]
        _require(re.match(r"(?:$|[.,;!?](?=\s|$))", tail))
        return _SCALE[short[0]], start + short.end(), False
    amount = _QUANTITY.match(text, start)
    _require(amount and currency_unit(amount["currency"] or "") == unit and amount["number"][0].isdigit()
             and len(amount["number"]) <= 18 and (not amount["unit"] or amount["unit"] in _SCALE))
    value, currency = _value(amount)
    _require(currency == unit and 0 < value == int(value))
    _require(re.match(r"(?:$|[.,;!?](?=\s|$)|\s+of\b)", text[amount.end():]))
    return int(value), amount.end(), True


def verify_basis_sources(cited: dict[str, str], facts: dict[str, str], rule: Predicate) -> None:
    """Check the written denominators and reject already-normalised report prices."""
    _require(rule.condition in (v for k, v in cited.items() if k.startswith("break")))
    # bind_exit has already checked every citation against its source field.
    # Use those boundaries: joining two form fields may omit a full stop.
    parts = [v for k, v in cited.items() if k.startswith("must")] + [rule.condition]
    scopes = set()
    matched = 0
    for sentence in parts:
        text = sentence.lower()
        for match in _PER.finditer(text):
            matched += 1
            _, end, _ = _basis_at(text, match.end(), rule.unit)
            if re.match(r"\s+of\b", text[end:]):
                scope = re.match(r"\s+of\s+([^,.;!?]+)", text[end:])
                _require(scope and scope[1].strip())
                scopes.add(" ".join(scope[1].split()).removeprefix("the "))
    _require(matched == len(_PER.findall(rule.text)) and matched and len(scopes) <= 1)

    # The plan consumes totals. A rate stored as plain money, even on just
    # one input, would silently introduce another denominator.
    _require(facts)
    for source in facts.values():
        text = source.lower()
        _require(not re.search(r"\b(?:per|each|every|apiece)\b", text))
        for amount in _QUANTITY.finditer(text):
            _require(not re.match(r"\s*(?:/|\ban?\s+)", text[amount.end():]))


def scaled_basis(rule: Predicate, plan: Plan, values: dict[str, Amount]) -> int | None:
    """Return the exact monetary multiplier, or None for a non-scaled rule."""
    text = rule.text.lower()
    bases = list(_PER.finditer(text))
    if not bases:
        return None
    _require(len(bases) <= 2 and rule.unit in CURRENCIES and rule.kind == "level" and rule.count == 1)
    _require(plan.steps and plan.outputs == [f"s{len(plan.steps)}"])
    final = plan.steps[-1]
    _require(final.operation == "divide" and len(final.inputs) == 2)
    top, bottom = (values.get(ref) for ref in final.inputs)
    _require(top and bottom and top.unit == bottom.unit == rule.unit and bottom.value > 0
             and top.period == bottom.period)
    _require(all(v.unit == rule.unit for v in values.values() if v.unit in CURRENCIES))

    # The model may cite just the monetary limit. Derive its denominator
    # from the immediately following words in the original written case.
    quote = rule.threshold.lower().strip()
    limits = list(re.finditer(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", text))
    _require(quote and len(limits) == 1)
    _require(not re.search(r"(?:[+−(£$€-]|\bminus|\bnegative)\s*$", text[:limits[0].start()]))
    limit = _QUANTITY.match(text, limits[0].start())
    _require(limit and currency_unit(limit["currency"] or "") == rule.unit and limit["number"][0].isdigit()
             and _value(limit) == (rule.limit, rule.unit) and limit.end() <= limits[0].end())
    linked = next((m for m in bases if text[limit.end():m.start()].isspace()), None)
    _require(linked)
    scale, end, explicit = _basis_at(text, linked.end(), rule.unit)
    _require(limits[0].end() in {limit.end(), end})
    if len(bases) == 1:
        _require(explicit)
    else:
        definition = next(m for m in bases if m is not linked)
        reference, _, named = _basis_at(text, definition.end(), rule.unit)
        _require(named and reference == scale)
    return scale

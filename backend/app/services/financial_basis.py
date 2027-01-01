"""Resolve the investor's monetary quote basis without adding an external price or FX rate."""
import re

from app.services.calculation_engine import Amount, Plan
from app.services.condition_verification import _QUANTITY, _SCALE, _value
from app.services.plan_predicate import Predicate


# Route malformed and unsupported bases here too: they cannot safely be
# interpreted as unscaled ratios. Ordinary prices per item are not affected.
_PER = re.compile(
    r"\bper\s+(?=[^\w\s]|\d|[a-z]{3}\s*\d|(?:\w+\s+)?(?:hundred|thousand|million|billion|trillion)\w*\b)",
    re.I,
)
_CURRENCIES = {"£", "$", "€"}


def has_scaled_basis(text: str) -> bool:
    return bool(_PER.search(text))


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
    _require(amount and amount["currency"] == unit and amount["number"][0].isdigit()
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
    _require(len(bases) <= 2 and rule.unit in _CURRENCIES and rule.kind == "level" and rule.count == 1)
    _require(plan.steps and plan.outputs == [f"s{len(plan.steps)}"])
    final = plan.steps[-1]
    _require(final.operation == "divide" and len(final.inputs) == 2)
    top, bottom = (values.get(ref) for ref in final.inputs)
    _require(top and bottom and top.unit == bottom.unit == rule.unit and bottom.value > 0
             and top.period == bottom.period)
    _require(all(v.unit == rule.unit for v in values.values() if v.unit in _CURRENCIES))

    # The model may cite just the monetary limit. Derive its denominator
    # from the immediately following words in the original written case.
    quote = rule.threshold.lower().strip()
    limits = list(re.finditer(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", text))
    _require(quote and len(limits) == 1)
    _require(not re.search(r"(?:[+−(£$€-]|\bminus|\bnegative)\s*$", text[:limits[0].start()]))
    limit = _QUANTITY.match(text, limits[0].start())
    _require(limit and limit["currency"] == rule.unit and limit["number"][0].isdigit()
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

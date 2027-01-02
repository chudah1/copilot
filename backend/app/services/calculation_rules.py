"""Versioned, server-owned numeric predicates. No model calls on save or edit."""
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import json
import re

from app.services.condition_verification import _Test, _test

VERSION = 2
_WINDOW = re.compile(r"\b(?:combined|sum|add up|rolling|trailing|together|aggregate\w*|"
                     r"(?:total\w*|average\w*|mean)\b.*\b(?:over|across)|"
                     r"(?:quarters?|months?|years?)\s+(?:total|average))\b")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def references(**fields: str | None) -> dict[str, str]:
    return {f"{prefix}{i}": s for prefix, value in fields.items()
            for i, s in enumerate(sentences(value or ""), 1)}


def condition_references(conditions: tuple[str | None, ...]) -> dict[str, str]:
    return references(**dict(zip(("why", "must", "break"), conditions)))


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class WrittenExit:
    """One explicit exit, independent of the report, classifier and proposed maths."""
    condition_id: str
    condition: str
    definition: str
    operator: str
    kind: str
    threshold: str
    contract_unit: str
    value: Fraction
    label: str | None
    cadence: str
    limit: str
    factors: tuple[str, ...]
    action: str = "exit"

    @property
    def unit(self) -> str:
        return self.contract_unit.split("/")[0]

    @property
    def comparison(self) -> str:
        if self.kind == "level":
            return "level"
        return {"%": "relative_change", "points": "points"}.get(self.unit, "absolute_change")


def _compile_exit(conditions) -> WrittenExit | None:
    from app.services.contract_terms import terms
    from app.services.figure_catalog import figures

    if len(conditions) != 3 or not conditions[2]:
        return None
    sources = {k: v for k, v in condition_references(conditions).items() if not k.startswith("why")}
    try:
        catalog = figures(sources, "c")
        rule = terms(conditions, sources, catalog)
    except (ValueError, ArithmeticError):
        return None  # A case with no supported calculation can still be saved.
    if rule is None:
        return None
    # Preserve the entire definition, including scope, exclusions and maturity.
    # A token set cannot tell "including X" from "excluding X".
    return WrittenExit(catalog[rule.limit].key, conditions[2], conditions[1] or "",
                       rule.operator, rule.kind, rule.threshold, rule.unit,
                       rule.value, rule.label, rule.cadence, rule.limit, rule.factors)


def _compile(conditions):
    rules = {}
    for key, text in condition_references(conditions).items():
        try:
            test = _test(text, stop=key.startswith("break"))
        except (ValueError, ArithmeticError):
            continue
        if test is not None:
            rules[key] = dict(asdict(test), metric=sorted(test.metric), threshold=str(test.threshold))
    return rules


def compile_rules(conditions: tuple[str | None, ...]) -> dict:
    rules = _compile(conditions)
    rule = _compile_exit(conditions)
    decisive = dict(asdict(rule), value=str(rule.value), factors=list(rule.factors)) if rule else None
    return {"version": VERSION, "digest": _digest([VERSION, conditions, rules, decisive]),
            "rules": rules, "exit": decisive}


def _current(conditions, stored) -> bool:
    return (isinstance(stored, dict) and stored.get("version") == VERSION
            and isinstance(stored.get("rules"), dict) and "exit" in stored
            and stored.get("digest") == _digest([VERSION, conditions, stored["rules"], stored["exit"]]))


def _restore(rule) -> WrittenExit | None:
    if rule is None:
        return None
    try:
        return WrittenExit(**dict(rule, value=Fraction(rule["value"]), factors=tuple(rule["factors"])))
    except (ValueError, TypeError, KeyError, ZeroDivisionError):
        return None


def compiled_exit(context: dict) -> WrittenExit | None:
    """Use the saved interpretation only for this exact revision of the written case."""
    conditions = context.get("conditions") or ()
    stored = context.get("calculation_rules")
    return _restore(stored["exit"]) if _current(conditions, stored) else _compile_exit(conditions)


def compiled_terms(context, written, constants):
    """Use the same saved exit for contract verification, including its exact unit basis."""
    from app.services.contract_terms import Terms, terms

    conditions = context["conditions"]
    stored = context.get("calculation_rules")
    if not _current(conditions, stored) or any(
            f.unit == "$" and f.quote.lower().endswith(("cent", "cents")) for f in constants.values()):
        # Includes legacy subunit quotes (e.g. cents) that require the report currency.
        return terms(conditions, written, constants)
    rule = _restore(stored["exit"])
    if not rule or written != {k: v for k, v in condition_references(conditions).items() if not k.startswith("why")}:
        return None
    limit = constants.get(rule.limit)
    if (not limit or limit.key != rule.condition_id or not rule.threshold.startswith(limit.quote)
            or written[limit.key][limit.start:limit.end] != limit.quote
            or limit.value * (100 if limit.unit == "fraction" else 1) != rule.value):
        return None
    if any(key not in constants for key in rule.factors):
        return None
    return Terms(rule.limit, rule.operator, rule.kind, rule.threshold, rule.contract_unit,
                 rule.value, rule.label, rule.factors, rule.cadence)


def load_rules(conditions, stored) -> dict[str, _Test]:
    """Reject old, partial and mismatched snapshots, including pre-migration rows."""
    if _current(conditions, stored):
        try:
            return {key: _Test(**dict(value, metric=set(value["metric"]),
                                      threshold=Decimal(value["threshold"])))
                    for key, value in stored["rules"].items()}
        except (ValueError, KeyError, TypeError, InvalidOperation):
            pass
    return {key: _Test(**dict(value, metric=set(value["metric"]), threshold=Decimal(value["threshold"])))
            for key, value in _compile(conditions).items()}


def window_size(rule: _Test, stop: str) -> int:
    return rule.count if rule.count > 1 and _WINDOW.search(stop.lower()) else 0

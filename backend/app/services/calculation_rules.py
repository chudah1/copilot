"""Versioned, server-owned numeric predicates. No model calls on save or edit."""
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from app.services.condition_verification import _Test, _test

VERSION = 1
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
    return {"version": VERSION, "digest": _digest([VERSION, conditions, rules]), "rules": rules}


def load_rules(conditions, stored) -> dict[str, _Test]:
    """Reject old, partial and mismatched snapshots, including pre-migration rows."""
    if isinstance(stored, dict) and stored.get("version") == VERSION:
        rules = stored.get("rules")
        if isinstance(rules, dict) and stored.get("digest") == _digest([VERSION, conditions, rules]):
            try:
                return {key: _Test(**dict(value, metric=set(value["metric"]),
                                          threshold=Decimal(value["threshold"])))
                        for key, value in rules.items()}
            except (ValueError, KeyError, TypeError, InvalidOperation):
                pass
    return {key: _Test(**dict(value, metric=set(value["metric"]), threshold=Decimal(value["threshold"])))
            for key, value in _compile(conditions).items()}


def window_size(rule: _Test, stop: str) -> int:
    return rule.count if rule.count > 1 and _WINDOW.search(stop.lower()) else 0

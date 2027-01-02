"""Read explicit local units without letting the model supply conversion factors."""
import re

from app.services.currencies import CURRENCIES
from app.services.figure_catalog import Figure
from app.services.quantity_math import Quantity


_NOUN = r"[A-Za-z][A-Za-z0-9-]{0,30}\b"
_WORD = (r"(?!(?:of|at|in|for|from|out|by|on|with|and|or|but|during|over|before|after|to|per|sold|shipped|delivered|left|"
         r"up|down|versus|vs|compared|this|last|next|was|were|is|are|as|while|when)\b)" + _NOUN)
_PHRASE = rf"{_WORD}(?:\s+{_WORD}){{0,2}}"
_PER = re.compile(rf"(?:\s+per\s+|\s*/\s*)(?:(?:shipped|delivered|sold)\s+)?({_PHRASE})", re.I)
_COUNT = re.compile(rf"\s+({_PHRASE})(?:\s+of\s+{_WORD})?", re.I)
_COMPARISON = re.compile(r"\s*,?\s*(?:versus|vs\.?|compared (?:with|to)|(?:up|down) from)\s+", re.I)
_DURATION = {"second", "minute", "hour", "day", "week", "month", "quarter", "year"}
_HYPHENATED = re.compile(r"[-‑‐](" + "|".join(_DURATION) + r")\b", re.I)
_MASS = {"ton", "short ton", "long ton", "metric ton", "tonne", "pound", "lb", "gram", "kilogram", "kg"}
_SYMBOL = re.compile(r"[kMGTmu]?(?:W|Wh|J|Hz|B)")


def _unit(word: str) -> str:
    if word in CURRENCIES or _SYMBOL.fullmatch(word):
        return word  # SI prefix case changes magnitude. Never infer a conversion.
    word = " ".join(word.lower().split())
    if word in {"us short tons", "us short ton"}:
        return "short ton"
    if word.endswith(("xes", "ches", "shes", "sses")):
        return word[:-2]
    return word if word.endswith(("ss", "us", "is", "as")) else word.removesuffix("s")


def source_quantities(facts: dict[str, str], catalog: dict[str, Figure]) -> dict[str, Quantity]:
    """Preserve occurrence IDs, exact values and only unambiguous measurement bases."""
    result, pending, declared = {}, {}, set()
    previous = None
    for ref, fig in catalog.items():
        source = facts.get(fig.key, "")
        if source[fig.start:fig.end] != fig.quote:
            raise ValueError("Source no longer matches catalog")
        unit = fig.unit
        count = _COUNT.match(source, fig.end) if unit == "number" else None
        if unit == "number" and (duration := _HYPHENATED.match(source, fig.end)):
            unit = duration[1].lower()
        elif count or unit in CURRENCIES:
            per = _PER.match(source, count.end() if count else fig.end)
            if per:
                if _PER.match(source, per.end()):
                    raise ValueError("Compound denominators are unsupported")
                base = _unit(per[1])
                numerator = _unit(count[1]) if count else unit
                declared.update((numerator, base))
                unit = f"{numerator}/{base}"
                previous = (fig.key, per.end(), fig.unit, unit)
            elif count:
                pending[ref] = count[1].split()
            elif previous and previous[0] == fig.key and previous[2] == unit and (
                _COMPARISON.fullmatch(source, previous[1], fig.start)
            ):
                unit = previous[3]
        result[ref] = Quantity(fig.value, unit)

    # A count label alone may be a role ("additions"), not a physical unit.
    for ref, words in pending.items():
        for length in range(len(words), 0, -1):
            name = _unit(" ".join(words[:length]))
            if name in declared or name in _DURATION or name in _MASS or _SYMBOL.fullmatch(name):
                result[ref] = Quantity(result[ref].value, name)
                break
    return result

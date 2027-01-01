"""Bind comparative periods to the report independently of both readers."""
import re

from app.services.calculation_engine import Plan
from app.services.condition_verification import _terms
from app.services.figure_catalog import Figure
from app.services.plan_windows import _PRIOR, _YOY


_CURRENT = re.compile(r"(?:this|the current) (?:quarter|year|month)")
_SAME = re.compile(r"(?:over|during|for|in) the same period")
_MOVE = re.compile(r"\b(?:fell|rose|grew|climbed|increased|decreased|dropped|went|moved|declined|edged (?:up|down))$")
_PERIOD = re.compile(r"\b(?:annual|year|quarter|month)(?:ly)?\b")


def _require(ok):
    if not ok:
        raise ValueError("Unproven relative comparison")


def _subject(text):
    # Keep scope modifiers, even common ones discarded as grammar by _terms.
    return _terms(text) | set(re.findall(r"\b(?:new|total|only)\b", text))


def _windows(text):
    text = _YOY.sub("", _PRIOR.sub("", text.lower()))
    return {word.removesuffix("ly").replace("annual", "year") for word in _PERIOD.findall(text)}


def _pair(source, entries):
    """Recognise 'from old to new' and 'to new from old', with local time labels."""
    _require(len(entries) == 2)
    (a, first), (b, second) = sorted(entries, key=lambda pair: pair[1].start)
    _require(first.unit == second.unit)
    text = source.lower()
    heading, _, start = text[:first.start].strip().rpartition(" ")
    _require(not re.search(r"\b(?:last|prior|previous|preceding|next|first|second|third|fourth)\b", heading))
    middle = text[first.end:second.start].strip()
    label, _, end = middle.rpartition(" ")
    tail = text[second.end:].strip(" .")
    _require((start, end) in {("from", "to"), ("to", "from")})
    if start == "from":
        previous, present, old, new = a, b, label, tail
    else:
        previous, present, old, new = b, a, tail, label
    _require(not old or _PRIOR.fullmatch(old) or _SAME.fullmatch(old))
    _require(not new or _CURRENT.fullmatch(new) or _SAME.fullmatch(new))
    heading = _MOVE.sub("", heading).strip()
    heading = re.sub(r"\b(?:in|for) (?:that|the same) (?:business|group|segment)$", "", heading)
    return (present, previous), _subject(heading), bool(_PRIOR.fullmatch(old))


def validate_change(plan: Plan, prior: set[str], written: dict[str, str],
                    facts: dict[str, str], catalog: dict[str, Figure]) -> None:
    """Only aligned, complete single series or explicitly defined per-unit comparisons."""
    definition = " ".join(v for k, v in written.items() if k.startswith("must")).lower()
    _require(_YOY.search(definition) or _PRIOR.search(definition))
    definition = _PRIOR.sub("", _YOY.sub("", definition))
    definition = re.sub(r"\b(?:change|changes|track|test|measure|compare)\b", "", definition)
    roles = [_subject(side) for side in re.split(r"\bper\b", definition)]
    _require(1 <= len(roles) <= 2 and all(roles))
    _require(len(roles) == len(set(map(frozenset, roles))))
    _require(plan.steps and plan.steps[-1].operation == "change")
    _require(len(plan.steps) == (3 if len(roles) == 2 else 1))
    _require(plan.outputs == [f"s{len(plan.steps)}"])
    grouped = {}
    for ref, figure in catalog.items():
        _require(figure.key in facts and facts[figure.key][figure.start:figure.end] == figure.quote)
        grouped.setdefault(figure.key, []).append((ref, figure))
    _require(len(grouped) == len(roles))
    observed = set().union(*(_windows(facts[key]) for key in grouped))
    required = _windows(definition)
    _require(len(observed) <= 1 and (not required or required == observed))
    pairs = [_pair(facts[key], entries) for key, entries in grouped.items()]
    _require(any(anchored for _, _, anchored in pairs))
    _require({pair[1] for pair, _, _ in pairs} == prior)
    expected = []
    for index, role in enumerate(roles):
        matches = [pair for pair, subject, _ in pairs if subject == role or
                   (index == 1 and subject == role | {"sale"} and
                    all(catalog[r].unit == "number" for r in pair))]
        _require(len(matches) == 1)
        expected.append(matches[0])
    _require(len(set(expected)) == len(pairs))
    current, previous = plan.steps[-1].inputs
    if len(roles) == 1:
        _require((current, previous) == expected[0])
        return
    _require((current, previous) == ("s1", "s2"))
    for step, refs in zip(plan.steps[:2], zip(*expected)):
        _require(step.operation == "divide" and tuple(step.inputs) == refs)


_CONTRAST = re.compile(r"\b(?:versus|vs\.?|compared (?:with|to)|(?:up|down) from)\b")
_NOW = re.compile(r"\b(?:this|(?:the )?current) (?:quarter|year|month)\b")
_CONFLICT = re.compile(r"\b(?:last|previous|prior|preceding|next|different) (?:quarter|month|period|year|basis)\b")


def validate_absolute_periods(plan: Plan, prior: set[str], facts: dict[str, str],
                              catalog: dict[str, Figure]) -> None:
    """The prior set must follow dated headings or a directly contrasted pair."""
    _require(plan.steps and plan.steps[-1].operation == "subtract" and prior)
    used = {r for step in plan.steps for r in step.inputs if r.startswith("f")}
    _require(prior < used <= catalog.keys())
    expected, quarters, windows = set(), set(), set()
    can_inherit = False
    for key, source in facts.items():
        entries = [(r, f) for r, f in catalog.items() if f.key == key]
        text = source.lower()
        if not any(r in used for r, _ in entries):
            _require(not entries or not (_PRIOR.search(text) or _NOW.search(text) or _CONTRAST.search(text)))
            can_inherit = False
            continue
        _require(all(r in used and source[f.start:f.end] == f.quote for r, f in entries))
        _require(not _CONFLICT.search(_PRIOR.sub("", text)))
        named = set(re.findall(r"\bq[1-4]\b", text))
        quarters.update(named)
        if named:
            windows.add("quarter")
        windows.update(_windows(text))
        older = list(_PRIOR.finditer(text))
        cuts = list(_CONTRAST.finditer(text))
        _require(len(older) <= 1 and len(cuts) <= 1)
        if cuts:
            _require(len(entries) == 2)
            (a, first), (b, second) = sorted(entries, key=lambda pair: pair[1].start)
            cut = cuts[0]
            _require(first.end <= cut.start() and cut.end() <= second.start)
            if older:
                old_first = older[0].start() < cut.start()
                _require(not old_first or _NOW.search(text[cut.end():]))
                _require(not _NOW.search(text[:cut.start()] if old_first else text[cut.end():]))
                expected.add(a if old_first else b)
            else:
                _require(can_inherit and re.search(r"\b(?:on|using) the same basis\b", text[:first.start])
                         and cut[0] in {"up from", "down from"})
                expected.add(b)
            can_inherit = bool(older)
        else:
            can_inherit = False
            _require(bool(older) != bool(_NOW.search(text)))
            if older:
                expected.update(r for r, _ in entries)
    _require(len(quarters) <= 1 and len(windows) <= 1 and expected == prior)

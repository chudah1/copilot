"""Resolve repeated exit tests from the written count and explicit report headings."""
from calendar import month_abbr, month_name
import re

from app.services.alert_measurements import _period
from app.services.condition_verification import _BEFORE, _NAMED_QUARTER, _QUANTITY, _YEAR
from app.services.plan_operands import normalize_numbers, require_reported
from app.services.figure_catalog import Figure


_RUN = r"consecutive|successive|straight|adjacent|back[ -]to[ -]back|in a row|running"
_WINDOW = re.compile(
    rf"(?<![\w.])(\d+) (?:(?:{_RUN}|reported|completed|fiscal|calendar) ){{0,3}}"
    rf"(quarters|halves|months|years|periods|reports|cohorts)\b(?: (?:{_RUN})\b)?"
)
_REPEAT = re.compile(rf"\b(?:{_RUN})\b")
_POOLED = re.compile(r"\b(?:total\w*|averag\w*|combined|together|pooled|aggregate\w*|cumulative|rolling|across)\b")
_HALVES = re.compile(r"\bfirst and second (?:fiscal |calendar )?halves\b", re.I)
_MONTHS = {name.lower(): month_name[i] for names in (month_name, month_abbr)
           for i, name in enumerate(names) if i}
_MONTH = "(?:" + "|".join(_MONTHS) + ")"
_QUARTER = re.compile(
    rf"(?:{_NAMED_QUARTER.pattern}|\b(?P<day>\d{{1,2}}) (?P<month>{_MONTH})\b"
    rf"|\b(?P<us_month>{_MONTH}) (?P<us_day>\d{{1,2}})\b)(?:,? (?P<year>{_YEAR.pattern}))?", re.I,
)


def _paired_halves(event: str) -> bool:
    if len(_HALVES.findall(event)) != 1 or len(set(_YEAR.findall(event))) > 1:
        return False
    # A shared heading alone could also describe a single annual total.
    figures = list(_QUANTITY.finditer(event))
    return any(re.fullmatch(r"\s*(?:and|&|,)\s*", event[a.end():b.start()], re.I)
               for a, b in zip(figures, figures[1:]))


def _quarters(event: str, count: int) -> tuple[str, ...]:
    dates = []
    for match in _QUARTER.finditer(event):
        label = match[0]
        month, day = match["month"] or match["us_month"], match["day"] or match["us_day"]
        canonical = f"{_MONTHS[month.lower()]} {day} {match['year'] or ''}" if month else label
        index = _period(canonical, "quarter")
        if index is None:
            raise ValueError("Not a quarter end")
        dates.append((index, label))
    # Without years, only the report's own contiguous sequence can establish
    # chronology. Never sort undated quarters or silently skip a missing one.
    if len(dates) < count or len({i for i, _ in dates}) != len(dates):
        raise ValueError("Missing or repeated quarter")
    dated = all(i > 4 for i, _ in dates)
    if dated:
        dates.sort()
    elif any(i > 4 for i, _ in dates) or _YEAR.search(event):
        raise ValueError("Ambiguous reporting year")
    for (a, _), (b, _) in zip(dates, dates[1:]):
        if b != (a + 1 if dated else a % 4 + 1):
            raise ValueError("Nonconsecutive quarter ends")
    return tuple(label for _, label in dates[-count:])


def required_periods(stop: str, count: int, event: str) -> tuple[str, ...]:
    """Return chronological labels only for explicitly separate, successive tests."""
    text = normalize_numbers(stop.lower())
    windows = [m for m in _WINDOW.finditer(text) if int(m[1]) > 1]
    if count == 1:
        # A duration threshold (e.g. runway below 18 months) is one result.
        if re.search(r"\b(?:twice|(?:both|consecutive|successive) (?:quarters|halves))\b", text):
            raise ValueError("Repeated test cannot be reduced to one result")
        for window in windows:
            prefix = text[:window.start()]
            repeated = window[2] in {"quarters", "halves"} or re.search(r"\bfor $", prefix)
            if _REPEAT.search(window[0]) or (repeated and not _BEFORE.search(prefix)):
                raise ValueError("Repeated test cannot be reduced to one result")
        return ()
    if not (2 <= count <= 4 and len(windows) == 1 and int(windows[0][1]) == count
            and _REPEAT.search(windows[0][0]) and not _POOLED.search(text)
            and not re.search(r"\bover (?:the )?$", text[:windows[0].start()])):
        raise ValueError("Expected an explicit run of separate results")
    require_reported(event)
    if re.search(r"\b(?:combined|together|pooled|aggregated?|cumulativ\w*|in total)\b", event, re.I):
        raise ValueError("Cannot establish separate reported periods")
    if windows[0][2] == "quarters":
        return _quarters(event, count)
    if windows[0][2] == "halves" and count == 2 and _paired_halves(event):
        return ("first half", "second half")
    raise ValueError("Unsupported or missing period headings")


def verify_paired_columns(periods: tuple[str, ...], catalog: dict[str, Figure],
                          sources: dict[str, str], columns: list[tuple[str, ...]]) -> None:
    """A paired heading fixes column order; two matching readers cannot swap it."""
    if periods != ("first half", "second half"):
        return
    rows = [(r, f) for r, f in catalog.items() if r.startswith("f")]
    paired = set()
    for (left, a), (right, b) in zip(rows, rows[1:]):
        if a.key != b.key or not re.fullmatch(r"\s*(?:and|&|,)\s*", sources[a.key][a.end:b.start], re.I):
            continue
        if left in paired or a.unit != b.unit:
            raise ValueError("Ambiguous paired series")
        paired.update((left, right))
        if ((left in columns[0]) != (right in columns[1]) or left in columns[1] or right in columns[0]):
            raise ValueError("Mismatched period columns")
    if not all(set(refs) & paired for refs in columns):
        raise ValueError("No paired observations")

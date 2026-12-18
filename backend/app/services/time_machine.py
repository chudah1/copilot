"""Three-year business replays. Only the requested stage leaves the server."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from app.services.company_research import Fact, REVENUE_TAGS, _facts, _pick, _source
from app.services.edgar import get_company_facts
from app.services.reasoning.simple_cache import TTLCache

_archive = TTLCache(ttl_seconds=3600, max_items=256)
_INCOME = ("NetIncomeLoss", "ProfitLoss")
_CASH = ("NetCashProvidedByUsedInOperatingActivities",)


@dataclass(frozen=True)
class Year:
    revenue: Fact
    profit: Fact
    cash: Fact

    def figures(self) -> list[float]:
        return [f.value / 1_000_000 for f in (self.revenue, self.profit, self.cash)]


@dataclass(frozen=True)
class Replay:
    prior: Year
    opening: Year
    next: Year
    final: Year


def build_archive(data: dict, today: date) -> dict[date, Replay]:
    """Index original annual reports once, not the latest restated history.

    The opening comparison must be printed in that very filing. Subsequent
    observations are frozen at their own first filing, including year three.
    """
    def series(tags):
        return _facts(data, tags, today, annual=True, original_only=True)

    revenue = series(REVENUE_TAGS)
    profit = series(_INCOME)
    cash = series(_CASH)

    def read(sales: Fact) -> Year | None:
        def same_period(rows, tags):
            return _pick([f for f in rows if f.accession == sales.accession and
                          (f.start, f.end, f.filed) == (sales.start, sales.end, sales.filed)], tags)

        income = same_period(profit, _INCOME)
        flow = same_period(cash, _CASH)
        if income and flow and sales.value > 0:
            return Year(sales, income, flow)
        return None

    # Exclude comparatives reprinted in later 10-Ks and unusually late reports.
    by_end: dict[date, list[Fact]] = {}
    for fact in revenue:
        if (fact.filed - fact.end).days <= 180:
            by_end.setdefault(fact.end, []).append(fact)
    years = []
    for end in sorted(by_end):
        rows = by_end[end]
        first = min(r.filed for r in rows)
        sales = _pick([r for r in rows if r.filed == first], REVENUE_TAGS)
        if sales and (year := read(sales)):
            years.append(year)

    archive = {}
    for opening, second, third, final in zip(years, years[1:], years[2:], years[3:]):
        sales = opening.revenue
        prior = _pick([r for r in revenue if r.accession == sales.accession and r.filed == sales.filed
                       and r.tag == sales.tag and r.end + timedelta(days=1) == sales.start], (sales.tag,))
        if not prior or not (previous := read(prior)):
            continue
        span = [previous, opening, second, third, final]
        if any(a.revenue.end + timedelta(days=1) != b.revenue.start or
               a.revenue.tag != b.revenue.tag or a.profit.tag != b.profit.tag
               for a, b in zip(span, span[1:])):
            continue
        if not sales.filed < second.revenue.filed < third.revenue.filed < final.revenue.filed:
            continue
        archive[sales.filed] = Replay(previous, opening, second, final)
    return archive


async def archive_for(symbol: str, today: date):
    key = f"{symbol}:{today}"
    cached = _archive.get(key)
    if cached is not None:
        return cached
    company = await get_company_facts(symbol)
    if not company:
        return None
    cik, data = company
    company = (data.get("entityName") or symbol).removesuffix(" /NEW").strip()
    result = (cik, company, build_archive(data, today))
    _archive.set(key, result)
    return result


def _story(before: Year, after: Year, label: str, final: bool) -> tuple[str, str]:
    delta = after.revenue.value / before.revenue.value - 1
    period = "in three years" if final else "in a year"
    sales = f"{label} barely changed" if abs(delta) < .001 else (
        f"{label} {'grew' if delta > 0 else 'fell'} {abs(delta):.1%} {period}"
    )
    def per_hundred(year: Year) -> str:
        amount = round(year.profit.value / year.revenue.value * 100, 2)
        return f"{'lost' if amount < 0 else 'kept'} ${abs(amount):,.2f}" if amount else "roughly broke even"

    basis = label.lower()
    earnings = (f"For every $100 in {basis}, the company {per_hundred(after)} "
                f"after expenses and taxes. In {before.revenue.end.year}, it {per_hundred(before)}.")
    cash = after.cash.value
    if cash < 0:
        flow = "Running the business used more cash than it brought in."
    elif cash == 0:
        flow = "Cash coming in from operations matched cash going out."
    elif before.cash.value < 0:
        flow = "Operations now brought in cash instead of using it up."
    elif before.cash.value == 0:
        flow = "Operations now brought in cash."
    else:
        change = cash / before.cash.value - 1
        flow = "Cash from operations barely changed." if abs(change) < .001 else (
            f"Cash from operations {'rose' if change > 0 else 'fell'} {abs(change):.1%}."
        )
    return sales + ".", f"{earnings} {flow}"


def stage(symbol: str, cik: str, company: str, replay: Replay, step: str) -> dict:
    opening = replay.opening
    current = {"opening": opening, "next": replay.next, "final": replay.final}[step]
    prior = replay.prior if step == "opening" else opening
    label = "Net revenue" if current.revenue.tag == "RevenuesNetOfInterestExpense" else "Sales"
    title, text = _story(prior, current, label, step == "final")

    def source(year):
        return {"filed": year.revenue.filed, "url": _source(cik, year.revenue)["url"]}

    identity = {"company": company, "ticker": symbol}
    result = {
        "id": opening.revenue.filed.isoformat(), "step": step, "filed": current.revenue.filed,
        "end": current.revenue.end, "figures": current.figures(), "title": title, "text": text,
        "revenueLabel": label,
    }
    if step != "final":
        return {**result, "identity": identity, "source": source(current),
                "prior": prior.figures(), "priorEnd": prior.revenue.end}
    return {
        **result, **identity, "sources": [source(y) for y in (opening, replay.next, replay.final)],
        "watch": {"key": "revenue_growth", "label": f"{label} growth",
                  "question": f"How have {symbol}’s {label.lower()} changed over the latest 12 months?"},
    }

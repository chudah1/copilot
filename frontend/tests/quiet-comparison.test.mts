import assert from "node:assert/strict";
import test from "node:test";
import type { Follow } from "../src/lib/following.ts";
import { beginSession, clearStoredTokens, signInMarker } from "../src/lib/auth-tokens.ts";
import { quietPair, quietSuggestion, unusedComparison } from "../src/lib/quiet-comparison.ts";
import type { ResearchValuation } from "../src/lib/research-valuation.ts";
import type { SavedIdea } from "../src/lib/research-ideas.ts";
import type { ResearchQuestion } from "../src/lib/research-intent.ts";
import { chooseResearchReturn } from "../src/lib/research-return.ts";

const checked_at = "2026-04-02T00:00:00Z";
const now = Date.parse(checked_at);
const filing = (cik: string, period_end = "2025-12-31") => ({
  url: `https://www.sec.gov/Archives/edgar/data/${cik}/000012345626000001/report.htm`,
  period_end, filed_at: "2026-02-01",
});
const figure: ResearchQuestion = {
  key: "revenue_growth", label: "Sales growth", value: 0, unit: "percent", period: "ttm",
  period_end: "2025-12-31", question: "Is the business growing?", as_of: "2026-04-02", sources: [filing("123")],
};
const follow: Follow = {
  ticker: "V", company_name: "Visa", questions: [figure], reviewed: [figure], latest: [figure],
  checked_at, created_at: checked_at,
};
const idea: SavedIdea = {
  id: "private-id", created_at: checked_at,
  idea: { question: "Who benefits from digital payments?", mode: "guide", title: "", explanation: "", counterpoint: "",
    companies: [["V", "123"], ["ABC", "456"]].map(([ticker, cik]) => ({ ticker, cik, name: ticker, role: "", connection: "", check: "" })) },
  tracks: [{ ticker: "V", latest: figure, reviewed: figure, checked_at }],
};
const item = chooseResearchReturn([idea], [], now)!;
const single = chooseResearchReturn([], [follow], now)!;

test("prefers two companies from the question, using an editorial peer only for one company", () => {
  assert.deepEqual(quietPair(item, now), {
    left: { ticker: "V", cik: "123" }, right: { ticker: "ABC", cik: "456" }, measure: "revenue_growth",
  });
  assert.deepEqual(quietPair(single, now), {
    left: { ticker: "V", cik: "123" }, right: { ticker: "MA" }, measure: "revenue_growth",
  });
});

test("only fresh, fully checked research with identifiable issuers can prompt a comparison", () => {
  assert.equal(quietPair(chooseResearchReturn([{ ...idea, tracks: [] }], [], now)!, now), null);
  assert.equal(quietPair({ ...item, gap: true }, now), null);
  assert.equal(quietPair(item, now + 49 * 3_600_000), null);
  const [first, peer] = idea.idea.companies;
  for (const companies of [
    [first, { ...peer, cik: undefined }], [first, { ...peer, cik: "123" }],
    [first, { ...peer, filing_url: filing("789").url }], [{ ...first, cik: "789" }, peer],
    [first, { ...peer, ticker: "X,Y" }], [first, first],
  ]) {
    const confused = { ...idea, idea: { ...idea.idea, companies } };
    assert.equal(quietPair(chooseResearchReturn([confused], [], now)!, now), null);
  }
  const reassigned = { ...figure, sources: [filing("789")] };
  assert.equal(quietPair(chooseResearchReturn([], [{ ...follow, latest: [reassigned] }], now)!, now), null);
  const tracked = { ...idea, idea: { ...idea.idea, companies: [first, peer, { ...peer, ticker: "AAA", cik: "789" }] },
    tracks: [...idea.tracks!, { ticker: "AAA", reviewed: reassigned, latest: reassigned, checked_at }] };
  assert.equal(quietPair(chooseResearchReturn([tracked], [], now)!, now)?.right.ticker, "AAA");
});

test("older filing-based questions use only the named company's filing and reject conflicting citations", () => {
  const [primary, other] = idea.idea.companies;
  const saved: SavedIdea = { ...idea, idea: {
    ...idea.idea, mode: "filing", checked_on: "2026-04-01", companies: [primary, { ...other, cik: undefined }],
    sources: [{ title: "V · Revenue", url: filing("123").url }, { title: "ABC · Revenue", url: filing("456").url }],
  } };
  assert.equal(quietPair(chooseResearchReturn([saved], [], now)!, now)?.right.cik, "456");
  saved.idea.sources![0].url = filing("789").url;
  assert.equal(quietPair(chooseResearchReturn([saved], [], now)!, now), null);
});

function valuation(ticker: string, cik: string): ResearchValuation {
  return {
    ticker, company_name: ticker, status: "available", as_of: "2026-04-02",
    period_start: "2025-01-01", period_end: "2025-12-31",
    revenue: 100, revenue_label: "Revenue", revenue_tag: "Revenues", revenue_growth: 0,
    net_income: 0, net_income_tag: "NetIncomeLoss", free_cash_flow: null, operating_margin: null,
    net_interest_income: null, book_equity: null, shares: null, shares_date: null, shares_source: null,
    equity_source: null, quote: null, multiples: null, quote_mode: "manual",
    financial_sources: { revenue_growth: [filing(cik), filing(cik, "2024-12-31")],
      revenue: [filing(cik)], net_income: [filing(cik)] },
  };
}
const a = valuation("V", "123");
const b = valuation("ABC", "456");
const pair = quietPair(item, now)!;

test("links only to a like-for-like measure with current reporting, matching issuers and filing proof", () => {
  assert.equal(quietSuggestion(pair, a, b, now)?.href, "/research/V?compare=ABC&measure=revenue_growth#compare");
  for (const report of [null, { ...b, ticker: "XXX" }, valuation("ABC", "789"), valuation("ABC", "123"),
    { ...b, period_end: "2025-12-30" }, { ...b, period_start: "2024-12-31" }, { ...b, as_of: "2025-11-05" },
    { ...b, revenue_tag: "SalesRevenueNet" }, { ...b, revenue_label: "Net revenue" },
    { ...b, revenue_growth: null }, { ...b, financial_sources: { revenue_growth: [filing("456")] } },
    { ...b, financial_sources: { revenue_growth: [filing("456"), filing("123", "2024-12-31")] } },
    { ...b, financial_sources: { revenue_growth: [{ ...filing("456"), filed_at: "2026-06-01" }, filing("456", "2024-12-31")] } },
  ]) assert.equal(quietSuggestion(pair, a, report, now), null);
  assert.equal(quietSuggestion(pair, a, b, now + 86_400_000), null);
  const profit = { ...pair, measure: "net_income" as const };
  assert.equal(quietSuggestion(profit, a, b, now)?.href, "/research/V?compare=ABC&measure=net_income#compare");
  assert.equal(quietSuggestion(profit, a, { ...b, net_income_tag: "ProfitLoss" }, now), null);
  assert.equal(quietSuggestion(profit, a, { ...b, financial_sources: { net_income: [filing("456")] } }, now), null);
});

test("only navigation uses up a pair; session storage stays opaque and resets on account changes without analytics", async () => {
  const local = new Map<string, string>();
  const tab = new Map<string, string>();
  function store(data: Map<string, string>) {
    return {
      getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => data.set(k, v),
      removeItem: (k: string) => data.delete(k), get length() { return data.size; }, key: (i: number) => [...data.keys()][i],
    };
  }
  Object.defineProperty(globalThis, "window", { configurable: true, value: {
    localStorage: store(local), sessionStorage: store(tab),
  } });
  const available = () => unusedComparison("V", "ABC", "revenue_growth");
  assert.equal(await available(), null);
  beginSession({ access_token: "private-token", refresh_token: "refresh" });
  const usePair = await available();
  assert.ok(usePair);
  assert.ok(await available());
  assert.equal(tab.size, 0);
  assert.equal(usePair(), true);
  assert.equal(await available(), null);
  assert.equal(await unusedComparison("ABC", "V", "revenue_growth"), null);
  const stored = JSON.stringify([...tab]);
  assert.equal(tab.size, 1);
  for (const text of ["ABC", "private-token", "private-id", item.question, local.get(signInMarker)!]) {
    assert.ok(!stored.includes(text));
  }
  const stale = await unusedComparison("V", "ABC", "free_cash_flow");
  beginSession({ access_token: "new-token", refresh_token: "other" });
  assert.equal(stale?.(), false);
  assert.equal(tab.size, 0);
  assert.ok(await available());
  clearStoredTokens();
  assert.equal(await available(), null);
});

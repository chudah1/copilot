import assert from "node:assert/strict";
import test from "node:test";
import type { ResearchValuation } from "../src/lib/research-valuation.ts";

process.env.NEXT_PUBLIC_ACTIVATION_METRICS = "true";
process.env.NEXT_PUBLIC_API_URL = "http://localhost:8011";
const { setChoice } = await import("../src/lib/activation.ts");
const { beginSession, clearStoredTokens, storeTokens } = await import("../src/lib/auth-tokens.ts");
const { startSavedComparison, takeSavedComparison } = await import("../src/lib/saved-comparison.ts");

const href = "/research/AAA?compare=BBB&measure=revenue_growth#compare";
const doc = { visibilityState: "visible" };
const requests: RequestInit[] = [];
test.beforeEach(() => {
  requests.length = 0;
  doc.visibilityState = "visible";
  const data = new Map<string, string>();
  const localStorage = {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    removeItem: (key: string) => data.delete(key),
  };
  Object.defineProperties(globalThis, {
    window: { configurable: true, value: Object.assign(new EventTarget(), { localStorage }) },
    document: { configurable: true, value: doc },
    localStorage: { configurable: true, value: localStorage },
  });
  globalThis.fetch = async (_, init) => {
    requests.push(init!);
    return new Response(null, { status: 204 });
  };
  beginSession({ access_token: "private", refresh_token: "refresh" });
  assert.equal(setChoice(true), true);
});

function report(ticker: string, cik: number) {
  const source = { period_end: "2025-12-31", filed_at: "2026-02-10",
    url: "https://www.sec.gov/Archives/edgar/data/" + cik + "/000012345625000001/report.htm" };
  return { ticker, company_name: ticker, status: "available", as_of: "2026-02-11", period_start: "2025-01-01",
    period_end: source.period_end, revenue_growth: 0, financial_sources: { revenue_growth: [source] },
    revenue_label: "Revenue", revenue: null, net_income: null, free_cash_flow: null, operating_margin: null,
    net_interest_income: null, book_equity: null, shares: null, shares_date: null, shares_source: null,
    equity_source: null, quote: null, multiples: null, quote_mode: "manual",
  } satisfies ResearchValuation;
}
const a = report("AAA", 1), b = report("BBB", 2);

test("a saved comparison counts once when the selected results arrive, not on a direct visit", () => {
  takeSavedComparison()(["AAA", "BBB"], "revenue_growth", [a, b]);
  startSavedComparison(href);
  const display = takeSavedComparison();
  display(["AAA", "BBB"], "revenue_growth", [a, undefined]);
  assert.equal(requests.length, 0);
  display(["AAA", "BBB"], "revenue_growth", [a, b]);
  assert.deepEqual(requests.map(r => r.body), ['{"stage":"comparison"}']);
  assert.equal(requests[0].referrerPolicy, "no-referrer");
  assert.equal(requests[0].credentials, "omit");
});

test("failed, missing or unsourced measures do not count even after a retry", () => {
  for (const row of [null, { ...b, status: "unavailable" as const }, { ...b, period_end: null },
    { ...b, ticker: "CCC" }, { ...b, revenue_growth: null }, { ...b, revenue_growth: NaN },
    { ...b, financial_sources: {} }, { ...b, as_of: "2024-03-11" }]) {
    startSavedComparison(href);
    const display = takeSavedComparison();
    display(["AAA", "BBB"], "revenue_growth", [a, row]);
    display(["AAA", "BBB"], "revenue_growth", [a, b]);
    assert.equal(requests.length, 0);
  }
});

test("a different selection during loading cancels the original comparison", () => {
  startSavedComparison(href);
  const display = takeSavedComparison();
  display(["AAA", "BBB"], "free_cash_flow", [a, undefined]);
  display(["AAA", "BBB"], "revenue_growth", [a, b]);
  assert.equal(requests.length, 0);
});

test("a hidden tab, withdrawal, sign-out, or a different signed-in account cancels pending work", () => {
  for (const change of [
    () => { doc.visibilityState = "hidden"; },
    () => { setChoice(false); setChoice(true); },
    () => beginSession({ access_token: "other", refresh_token: "other" }),
    () => clearStoredTokens(),
  ]) {
    startSavedComparison(href);
    const display = takeSavedComparison();
    change();
    display(["AAA", "BBB"], "revenue_growth", [a, undefined]);
    doc.visibilityState = "visible";
    display(["AAA", "BBB"], "revenue_growth", [a, b]);
    assert.equal(requests.length, 0);
  }
});

test("no retrospective counting after opting in or opening a background tab", () => {
  setChoice(false);
  startSavedComparison(href);
  setChoice(true);
  takeSavedComparison()(["AAA", "BBB"], "revenue_growth", [a, b]);
  doc.visibilityState = "hidden";
  startSavedComparison(href);
  doc.visibilityState = "visible";
  takeSavedComparison()(["AAA", "BBB"], "revenue_growth", [a, b]);
  assert.equal(requests.length, 0);
});

test("an abandoned navigation expires and a token refresh does not change accounts", t => {
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  startSavedComparison(href);
  now += 120_000;
  takeSavedComparison()(["AAA", "BBB"], "revenue_growth", [a, b]);
  assert.equal(requests.length, 0);
  startSavedComparison(href);
  storeTokens({ access_token: "rotated", refresh_token: "rotated" });
  takeSavedComparison()(["AAA", "BBB"], "revenue_growth", [a, b]);
  assert.equal(requests.length, 1);
});

test("a multi-company comparison waits for all requested peers, then consumes the navigation", t => {
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  startSavedComparison(href.replace("BBB", "BBB,CCC"));
  const display = takeSavedComparison();
  const symbols = ["AAA", "BBB", "CCC"];
  display(symbols, "revenue_growth", [a, b, undefined]);
  assert.equal(requests.length, 0);
  const reports = [a, b, report("CCC", 3)];
  display(symbols, "revenue_growth", reports);
  assert.equal(requests.length, 1);
  now += 31 * 60_000; // beyond the general event deduplication window
  display(symbols, "revenue_growth", reports);
  takeSavedComparison()(symbols, "revenue_growth", reports);
  assert.equal(requests.length, 1);
});

test("ratio comparisons require both source figures and two distinct issuers", () => {
  const compare = (row: ResearchValuation) => {
    startSavedComparison(href.replace("revenue_growth", "net_income"));
    takeSavedComparison()(["AAA", "BBB"], "net_income", [profit(a), row]);
  };
  function profit(row: ResearchValuation) {
    const sources = row.financial_sources.revenue_growth;
    return { ...row, revenue: 100, net_income: -1, financial_sources: { revenue: sources, net_income: sources } };
  }
  compare({ ...profit(b), financial_sources: { net_income: b.financial_sources.revenue_growth } });
  compare({ ...profit(b), financial_sources: {
    net_income: b.financial_sources.revenue_growth,
    revenue: [...b.financial_sources.revenue_growth, ...a.financial_sources.revenue_growth],
  } });
  compare({ ...profit(a), ticker: "BBB" });
  assert.equal(requests.length, 0);
  compare(profit(b));
  assert.equal(requests.length, 1);
});

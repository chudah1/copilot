import assert from "node:assert/strict";
import test from "node:test";
import { comparisonNotes, comparisonPeers, comparisonStarter, comparisonValue } from "../src/lib/company-comparison.ts";
import { earningsScenarioValue, manualMultiples, researchValuationPath, type ResearchValuation } from "../src/lib/research-valuation.ts";

const base = {
  ticker: "TEST", company_name: "Example", status: "available", as_of: "2025-05-05",
  period_start: "2024-04-01", period_end: "2025-03-31", revenue: 10e9, revenue_label: "Revenue", net_income: 2e9,
  revenue_tag: "Revenues", net_income_tag: "NetIncomeLoss",
  free_cash_flow: 1e9, operating_margin: 20, revenue_growth: 10, net_interest_income: null,
  book_equity: 5e9, shares: null, shares_date: null, shares_source: null,
  equity_source: null, financial_sources: {}, quote: null, multiples: null, quote_mode: "manual",
} satisfies ResearchValuation;

test("comparison links keep at most two distinct, valid peers and handle either starting company", () => {
  assert.deepEqual(comparisonPeers("V", "v, ../,ma,MA,BRK.B,AMZN"), ["MA", "BRK.B"]);
  assert.deepEqual(comparisonPeers("V", null), []);
  assert.equal(comparisonStarter("V")?.peer, "MA");
  assert.equal(comparisonStarter("MA")?.peer, "V");
  assert.equal(comparisonStarter("TEST"), undefined);
});

test("per $100 comparisons preserve losses, zero and missing data without guessing", () => {
  assert.equal(comparisonValue(base, "net_income"), 20);
  assert.equal(comparisonValue({ ...base, free_cash_flow: -1e9 }, "free_cash_flow"), -10);
  assert.equal(comparisonValue({ ...base, revenue_growth: -4 }, "revenue_growth"), -4);
  assert.equal(comparisonValue({ ...base, net_income: 0 }, "net_income"), 0);
  assert.equal(comparisonValue({ ...base, free_cash_flow: null }, "free_cash_flow"), null);
  for (const revenue of [null, -1, 0, Infinity]) {
    assert.equal(comparisonValue({ ...base, revenue }, "net_income"), null);
  }
  assert.equal(comparisonValue({ ...base, status: "unavailable" }, "revenue_growth"), null);
});

test("readers see period and accounting differences before interpreting figures", () => {
  const notes = (overrides: Partial<ResearchValuation>) =>
    comparisonNotes([base, { ...base, ticker: "B", ...overrides }], "net_income").join(" ");
  assert.equal(notes({}), "");
  assert.match(notes({ period_end: "2025-02-28" }), /periods differ/);
  assert.match(notes({ period_start: "2024-04-02" }), /periods differ/);
  assert.match(notes({ revenue_label: "Net revenue" }), /Bank net revenue/);
  assert.match(notes({ revenue_tag: "SalesRevenueNet" }), /revenue definitions/);
  assert.match(notes({ net_income_tag: "ProfitLoss" }), /profit on different bases/);
  assert.match(notes({ period_start: null }), /couldn’t verify/);
  assert.match(notes({ as_of: "2025-05-06" }), /different dates/);
});

test("manual market capitalization produces reproducible trailing multiples", () => {
  assert.deepEqual(manualMultiples(base, "40"), {
    market_cap: 40e9, price_earnings: 20, price_sales: 4, price_book: 8, price_free_cash_flow: 40,
  });
  for (const input of ["", "-5", "0", "NaN", "Infinity"]) assert.equal(manualMultiples(base, input), null);
  const loss = manualMultiples({ ...base, net_income: -2e9, free_cash_flow: 0 }, "40");
  assert.equal(loss?.price_earnings, null);
  assert.equal(loss?.price_free_cash_flow, null);
});

test("scenario model discounts a future equity value, not a forecast return", () => {
  const assumptions = { growthPct: 10, multiple: 20, discountPct: 10, years: 5 };
  assert.ok(Math.abs(earningsScenarioValue(2e9, assumptions)! - 40e9) < 0.01);
  assert.equal(earningsScenarioValue(-1, assumptions), null);
  assert.equal(earningsScenarioValue(2e9, { ...assumptions, years: 0 }), null);
  assert.equal(earningsScenarioValue(2e9, { ...assumptions, growthPct: Infinity }), null);
});

test("every comparison request uses the same explicit historical cutoff", () => {
  assert.equal(researchValuationPath("NVDA", "2020-12-31"), "/api/research/companies/NVDA/valuation?as_of=2020-12-31");
  assert.equal(researchValuationPath("BRK.B", ""), "/api/research/companies/BRK.B/valuation");
});

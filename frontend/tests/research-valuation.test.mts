import assert from "node:assert/strict";
import test from "node:test";
import { earningsScenarioValue, manualMultiples, researchValuationPath, type ResearchValuation } from "../src/lib/research-valuation.ts";

const base = {
  ticker: "TEST", company_name: "Example", status: "available", as_of: "2025-05-05",
  period_end: "2025-03-31", revenue: 10e9, revenue_label: "Revenue", net_income: 2e9,
  free_cash_flow: 1e9, operating_margin: 20, revenue_growth: 10, net_interest_income: null,
  book_equity: 5e9, shares: null, shares_date: null, shares_source: null,
  equity_source: null, financial_sources: {}, quote: null, multiples: null, quote_mode: "manual",
} satisfies ResearchValuation;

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

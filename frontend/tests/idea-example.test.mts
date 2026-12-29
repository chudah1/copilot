import assert from "node:assert/strict";
import test from "node:test";
import { exampleChange } from "../src/lib/idea-example.ts";
import type { AnnualResult } from "../src/lib/annual-trends.ts";
import type { ResearchSnapshot } from "../src/lib/research-report.ts";

const url = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/0000000001-26-000001-index.htm";
const company = { ticker: "ONE", name: "One", role: "Supplier", check: "Read the filing.", connection: "Sells equipment.", filing_url: url };
function year(year: number, revenue: number): AnnualResult {
  const end = year + "-12-31";
  return {
    period_start: year + "-01-01", period_end: end, revenue, revenue_tag: "Revenues", revenue_label: "Revenue",
    net_income: null, operating_cash_flow: null, source: { period_end: end, filed_at: "2026-02-10", url },
  };
}
const before = year(2024, 100);
const after = year(2025, 120);
const report: ResearchSnapshot = {
  ticker: company.ticker, company_name: company.name, as_of: "2026-08-19", period_end: "2026-06-30",
  period: "ttm", filed_at: "2026-08-02", source_url: null, status: "available", metrics: [], history: [before, after],
};
const compare = (...history: AnnualResult[]) => exampleChange(company, { ...report, history });

test("uses the newest full years, not the rolling figure or largest change", () => {
  const history = [after, year(2023, 1), before];
  assert.deepEqual(compare(...history), { before, after, percent: 20, label: "Revenue" });
  const bank = (row: AnnualResult) => ({ ...row, revenue_tag: "RevenuesNetOfInterestExpense", revenue_label: "Net revenue" });
  const later = bank({ ...after, revenue: 75 });
  assert.deepEqual(compare(bank(before), later), { before: bank(before), after: later, percent: -25, label: "Net revenue" });
  assert.equal(compare(before, { ...after, revenue: 0 })?.percent, -100);
});

test("does not substitute an older year when the newest comparison is unreliable", () => {
  for (const latest of [
    { ...after, revenue: 100 }, { ...after, revenue: NaN }, { ...after, revenue: Infinity },
    { ...after, revenue_label: "Net revenue" }, { ...after, revenue_tag: "SalesRevenueNet" },
    { ...after, period_start: "2025-02-01" }, { ...after, period_start: "2025-01-02" },
    { ...after, period_start: undefined }, { ...after, period_end: "2025-02-30" },
  ]) assert.equal(compare(year(2023, 20), before, latest), null);
  assert.equal(compare(year(2023, 90), after), null);
  assert.equal(compare(year(2024, 0), after), null);
  assert.equal(compare(year(2024, -2), after), null);
  assert.equal(compare(before, before, after), null);
  assert.equal(compare(before, after, after), null);
  assert.equal(compare(after), null);
});

test("requires the right issuer, period and evidence available by the report date", () => {
  const other = url.replace("/data/1/", "/data/2/");
  for (const changes of [
    { ticker: "TWO" }, { source_url: other }, { period_end: "2025-06-30" }, { as_of: "2025-12-01" },
    { status: "unsupported" as const }, { history: undefined },
  ]) assert.equal(exampleChange(company, { ...report, ...changes }), null);
  assert.equal(exampleChange({ ...company, filing_url: other }, report), null);
  assert.equal(exampleChange({ ...company, filing_url: undefined, cik: "2" }, report), null);
  for (const changes of [
    { url: other }, { url: url.replace("sec.gov", "sec.gov.example.com") }, { url: url + "/../" },
    { period_end: before.period_end }, { filed_at: "2025-12-01" }, { filed_at: "2026-08-20" },
    { filed_at: "2026-02-31" },
  ]) assert.equal(compare(before, { ...after, source: { ...after.source, ...changes } }), null);
  assert.equal(compare({ ...before, source: { ...before.source, filed_at: "2026-03-01" } }, after), null);
});

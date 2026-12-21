import assert from "node:assert/strict";
import test from "node:test";
import { reportLead, reportPath } from "../src/lib/research-report.ts";

function figure(key: string, value: number | null, label = key) {
  return { key, value, label, unit: "USD" as const,
    sources: [{ filed_at: "2025-08-01", period_end: "2025-06-30", url: "https://www.sec.gov/Archives/example" }] };
}

test("the first report can fall back; an explicit period or historical request cannot", () => {
  assert.equal(reportPath("BRK.B"), "/api/research/companies/BRK.B?period=ttm&fallback=annual");
  assert.equal(reportPath("TEST", "ttm"), "/api/research/companies/TEST?period=ttm");
  assert.equal(reportPath("TEST", undefined, "2020-01-01"), "/api/research/companies/TEST?period=ttm&as_of=2020-01-01");
  assert.equal(reportPath("TEST", "quarterly"), "/api/research/companies/TEST?period=quarterly");
});

test("the headline compares like periods and uses profit after expenses, not operating margin", () => {
  const figures = [figure("revenue", 45000), figure("revenue_growth", 12.81),
    figure("net_income", 8400), figure("operating_margin", 22)];
  assert.equal(reportLead(figures, "ttm"),
    "Sales rose 12.8% compared with the previous 12 months. For every $100 in sales, the company earned $18.67 after expenses.");
  assert.match(reportLead(figures, "quarterly")!, /same quarter last year/);
  assert.match(reportLead(figures, "annual")!, /previous financial year/);
});

test("losses, break-even and bank net revenue are described without implying a stock return", () => {
  const bank = [figure("revenue", 1000, "Net revenue"), figure("revenue_growth", -2)];
  assert.equal(reportLead([...bank, figure("net_income", -50)], "annual"),
    "Net revenue fell 2% compared with the previous financial year. For every $100 in net revenue, the company lost $5.00.");
  assert.match(reportLead([figure("revenue", 200), figure("revenue_growth", 0), figure("net_income", 0)], "ttm")!,
    /stayed flat.*broke even/);
  assert.match(reportLead([figure("revenue", 1000), figure("revenue_growth", -0.001), figure("net_income", 0.01)], "ttm")!,
    /fell less than 0.1%.*less than \$0.01/);
});

test("a missing or unsourced value is not presented as zero, and sales must be positive for a ratio", () => {
  const revenue = figure("revenue", 3000000);
  const profit = figure("net_income", 15);
  assert.equal(reportLead([{ ...revenue, sources: [] }, profit], "ttm"), null);
  assert.equal(reportLead([revenue, { ...profit, sources: [] }, figure("revenue_growth", null)], "quarterly"), "Sales were $3M.");
  assert.equal(reportLead([figure("revenue", 0), profit], "annual"), "Sales were $0.");
  assert.equal(reportLead([revenue, figure("net_income", NaN)], "annual"), "Sales were $3M.");
});

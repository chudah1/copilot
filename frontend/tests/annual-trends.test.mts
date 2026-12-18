import assert from "node:assert/strict";
import test from "node:test";
import { annualChange, annualValue, chartScale, compareYears, type AnnualResult } from "../src/lib/annual-trends.ts";

const point: AnnualResult = {
  period_end: "2025-12-31", revenue: 100, net_income: 15, operating_cash_flow: null,
  source: { period_end: "2025-12-31", filed_at: "2026-02-01", url: "https://www.sec.gov/" },
};
const prior = { ...point, period_end: "2024-12-31", revenue: 80, net_income: 8 };

test("multi-year differences are totals; margins use percentage points", () => {
  const older = { ...prior, period_end: "2021-12-31", operating_margin: -5 };
  assert.deepEqual(compareYears(older, point, "revenue"), { difference: 20, percent: 25, reason: null });
  assert.deepEqual(compareYears(older, { ...point, operating_margin: 3 }, "operating_margin"),
    { difference: 8, percent: null, reason: null });
  assert.equal(annualChange(point, older, "revenue"), null);
});

test("a loss or zero base still has a dollar difference, not growth", () => {
  for (const value of [-10, 0]) {
    assert.deepEqual(compareYears({ ...prior, net_income: value }, point, "net_income"),
      { difference: 15 - value, percent: null, reason: null });
  }
  assert.equal(compareYears(prior, point, "operating_cash_flow").reason, "Missing figure");
});

test("changes in accounting definitions block only affected comparisons", () => {
  const sales = { ...prior, revenue_tag: "Revenues" };
  const other = { ...point, revenue_tag: "SalesRevenueNet" };
  assert.equal(compareYears(sales, other, "net_margin").reason, "Different definitions");
  assert.equal(annualChange(other, sales, "revenue"), null);
  assert.equal(compareYears(sales, other, "net_income").difference, 7);
  assert.equal(compareYears({ ...prior, net_income_tag: "ProfitLoss" },
    { ...point, net_income_tag: "NetIncomeLoss" }, "net_income").difference, null);
  assert.equal(compareYears({ ...prior, period_start: "2023-12-17" },
    { ...point, period_start: "2025-01-01" }, "revenue").reason, "Different year lengths");
});

test("annual changes distinguish percent growth from percentage-point changes in margin", () => {
  assert.equal(annualChange(point, prior, "revenue"), 25);
  assert.equal(annualChange(point, prior, "net_margin"), 5);
  assert.equal(annualValue({ ...point, net_income: -20 }, "net_margin"), -20);
  assert.equal(annualValue({ ...point, revenue: 0 }, "net_margin"), null);
  assert.equal(annualValue({ ...point, net_income: null }, "net_margin"), null);
});

test("no misleading growth across gaps, definition changes or missing and negative bases", () => {
  assert.equal(annualChange(point, undefined, "revenue"), null);
  assert.equal(annualChange(point, { ...prior, period_end: "2023-12-31" }, "revenue"), null);
  assert.equal(annualChange(point, { ...prior, revenue_label: "Net revenue" }, "revenue"), null);
  assert.equal(annualChange(point, { ...prior, net_income: -1 }, "net_income"), null);
  assert.equal(annualChange(point, prior, "operating_cash_flow"), null);
});

test("chart bounds include zero and represent missing, negative and flat years", () => {
  for (const values of [[null, 0], [null], [-5, -3], [2, 9], [-3, 2, 0], [1e10, 0]] as (number | null)[][]) {
    const { ticks, position } = chartScale(values);
    assert.ok(ticks.includes(0));
    for (const value of values.concat(0)) {
      if (value == null) continue;
      assert.ok(position(value) >= 0 && position(value) <= 100);
      assert.equal(Math.sign(position(value) - position(0)), Math.sign(value));
    }
  }
});

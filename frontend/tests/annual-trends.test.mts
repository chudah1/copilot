import assert from "node:assert/strict";
import test from "node:test";
import { annualChange, annualValue, chartScale, type AnnualResult } from "../src/lib/annual-trends.ts";

const point: AnnualResult = {
  period_end: "2025-12-31", revenue: 100, net_income: 15, operating_cash_flow: null,
  source: { period_end: "2025-12-31", filed_at: "2026-02-01", url: "https://www.sec.gov/" },
};
const prior = { ...point, period_end: "2024-12-31", revenue: 80, net_income: 8 };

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

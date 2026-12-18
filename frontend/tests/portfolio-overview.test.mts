import assert from "node:assert/strict";
import test from "node:test";
import { allocationByValue, evidenceQueue, weightLabel } from "../src/lib/portfolio-overview.ts";
import type { Holding, HoldingPulse, LivePrice } from "../src/types/index.ts";

const holding = (ticker: string, value: number | null) =>
  ({ id: ticker, ticker, current_value: value } as Holding);

test("allocation follows live prices, orders by value and groups the long tail", () => {
  const holdings = [holding("A", 1), holding("B", 25), holding("C", 20), holding("D", 10), holding("E", 5)];
  const prices = { A: { current_value: 40 } as LivePrice };
  const segments = allocationByValue(holdings, prices, 100);
  assert.deepEqual(segments.map(s => s.holding?.ticker), ["A", "B", "C", undefined]);
  assert.deepEqual(segments.map(s => Math.round(100 * s.weight)), [40, 25, 20, 15]);
  assert.equal(weightLabel(0.01), "<0.1%");
  assert.equal(weightLabel(99.99), ">99.9%");
});

test("no allocation for one holding, missing data, or a snapshot inconsistent with the total", () => {
  const a = holding("A", 10);
  assert.deepEqual(allocationByValue([a], {}, 10), []);
  assert.deepEqual(allocationByValue([a, holding("B", null)], {}, 10), []);
  assert.deepEqual(allocationByValue([a, holding("B", 4)], {}, 22), []);
  assert.deepEqual(allocationByValue([a, holding("B", -5)], {}, 5), []);
});

test("reviews list decisions before watch items without including setup or stale reminders", () => {
  const pulse = (ticker: string, pulse_status: string, pulse_basis: string, urgency_score: number) =>
    ({ ticker, pulse_status, pulse_basis, urgency_score, has_thesis: true, unresolved_event_count: pulse_status === "review" ? 1 : 0 } as HoldingPulse);
  const items = [
    pulse("A", "watch", "evidence", 20), pulse("B", "review", "evidence", 2),
    pulse("C", "review", "case_review", 40), pulse("D", "intact", "none", 0),
    { ...pulse("G", "review", "evidence", 100), unresolved_event_count: 0 },
    pulse("E", "review", "evidence", 9), pulse("F", "review", "missing_case", 99),
  ];
  assert.deepEqual(evidenceQueue(items).map(item => item.ticker), ["E", "B", "A"]);
  assert.equal(items[0].ticker, "A");
});

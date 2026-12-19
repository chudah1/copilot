import assert from "node:assert/strict";
import test from "node:test";
import { conditionText, decisionTitle } from "../src/lib/decision-journal.ts";

test("quarterly answers describe intent, not a trade", () => {
  const review = { source: "quarterly_review" as const, action: null, answers: [] };
  assert.equal(decisionTitle({ ...review, verdict: "no" }), "You wouldn’t buy again");
  assert.equal(decisionTitle({ ...review, verdict: "not_sure" }), "You weren’t sure you’d buy again");
});

test("check-ins retain the decision behind a generic held bucket", () => {
  const entry = {
    source: "thesis_check_in" as const, verdict: "held", action: null,
    answers: [{ label: "Margins", status: "weakened" as const, note: null }],
  };
  assert.equal(decisionTitle(entry), "Your reason looked weaker");
  assert.equal(decisionTitle({ ...entry, action: "rewrite" }), "You chose to rewrite your reason");
  assert.equal(decisionTitle({ ...entry, answers: [] }), "You reviewed your reason");
});

test("checked figures distinguish percentages from ratios and omit missing values", () => {
  const growth = { metric: "revenue_growth_yoy", threshold: 0.2, value_now: 0.193, operator: ">=", held: false };
  assert.equal(conditionText(growth), "Year-on-year revenue growth was 19.3%. Your threshold was at least 20%.");
  assert.equal(conditionText({ ...growth, metric: "pe_ratio", threshold: 20, value_now: 19.3 }),
    "Price-to-earnings ratio was 19.3. Your threshold was at least 20.");
  assert.equal(conditionText({ ...growth, value_now: NaN }), null);
  assert.equal(conditionText({ ...growth, metric: "unknown" }), null);
});

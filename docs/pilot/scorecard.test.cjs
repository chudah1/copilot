const { test } = require("node:test");
const assert = require("node:assert/strict");
const { summary, validate, week, slots } = require("./scorecard.js");

const now = Date.UTC(2026, 11, 22, 12);
const started = now - week;
const backup = row => ({ version: 1, rows: [row, ...Array(slots - 1).fill(null)] });

test("strict time targets use attempts, not just the people who finished", () => {
  const result = summary([
    { started, report: "solo", reportSeconds: 29, follow: "solo", followSeconds: 89 },
    { started, report: "solo", reportSeconds: 30, follow: "solo", followSeconds: 90 },
    { started, report: "assisted", reportSeconds: 10, follow: "assisted", followSeconds: 25 },
    { started, report: "stopped", follow: "skipped" },
    { started, report: "coverage" },
    { started, report: "solo", follow: "failed" },
    { started, report: "solo", reportSeconds: 18, follow: "passed" },
    { started }, null,
  ], now);
  assert.deepEqual(result.reports, { attempts: 6, solo: 4, under: 2, untimed: 1, median: 29 });
  assert.deepEqual(result.follows, { attempts: 4, solo: 2, under: 1, untimed: 0, median: 89.5 });
  assert.equal(result.followed, 3);
  assert.equal(result.declinedFollow, 1);
  assert.equal(result.missingCoverage, 1);
});

test("assistance, missing answers, and non-owners do not inflate results", () => {
  const result = summary([
    { started, report: "solo", understanding: "both", reason: "other", blocker: "none" },
    { started, report: "assisted", understanding: "both", reason: "saved", blocker: "language" },
    { started, report: "solo", understanding: "risk", reason: "missed", blocker: "risk" },
    { started, report: "solo", understanding: "skipped", reason: "skipped", blocker: "language" },
  ], now);
  assert.equal(result.understood, 1);
  assert.equal(result.assessed, 3);
  assert.equal(result.reasons, 1);
  assert.equal(result.owners, 2);
  assert.deepEqual(result.blockers, [["Understanding the figures", 2], ["Finding a risk", 1]]);
});

test("a full week must pass and a missing answer is not a negative response", () => {
  const result = summary([
    { started, returnVisit: "second" }, { started, returnVisit: "same" },
    { started, returnVisit: "unknown" }, { started, returnVisit: "no" },
    { started }, { started: started + 1 }, null,
  ], now);
  assert.equal(result.started, 6);
  assert.equal(result.pending, 1);
  assert.equal(result.due, 1);
  assert.equal(result.unknown, 2);
  assert.equal(result.replied, 3);
  assert.equal(result.returned, 2);
  assert.equal(result.secondCompany, 1);
});

test("restore only accepts ten known slots and valid observations", () => {
  assert.ok(validate(backup({ started, ended: started + 70000, returnVisit: "second", report: "solo", reportSeconds: 0 }), now));
  assert.ok(validate(backup(null), now));
  for (const row of [
    { started, email: "not allowed" }, { started, blocker: "__proto__" }, { started, report: "other" },
    { started, report: "stopped", reportSeconds: 30 }, { started, follow: "solo", followSeconds: -1 },
    { started: started + 1, returnVisit: "no" }, { started, ended: now + 1 }, {}, "not a session",
  ]) assert.equal(validate(backup(row), now), false);
  assert.equal(validate({ version: 1, rows: [] }), false);
  assert.equal(validate({ ...backup(null), version: 2 }), false);
});

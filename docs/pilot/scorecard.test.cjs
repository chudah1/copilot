const { test } = require("node:test");
const assert = require("node:assert/strict");
const { summary, validate, week, slots, pack, idea, key } = require("./scorecard.js");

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

test("company v1 data stays compatible; studies never share storage or restore each other", () => {
  const original = backup({ started, report: "solo", reason: "saved" });
  assert.equal(key, "penkeep:moderator:12b:v1");
  assert.notEqual(idea.key, key);
  assert.deepEqual(pack(original.rows), original);
  assert.equal(validate(original, now), true);
  assert.equal(idea.validate(original, now), false);
  assert.equal(idea.validate(backup(null), now), false);
  assert.equal(validate(idea.pack(backup(null).rows), now), false);
  assert.equal(idea.validate(idea.pack(original.rows), now), false);
  const restore = row => idea.validate(idea.pack(backup(row).rows), now);
  assert.equal(restore({ started, payment: "solo", review: "assisted", returnVisit: "revisited" }), true);
  for (const row of [
    { started, question: "private" }, { started, scope: "unknown" }, { started, review: "solo", followSeconds: 33 },
    { started, returnVisit: "second" }, { started: started + 1, returnVisit: "revisited" },
  ]) assert.equal(restore(row), false);
});

test("idea tasks count help and misses separately from missing assessments; examples aren't follows or returns", () => {
  const sessions = [
    { started, payment: "solo", risk: "missed", source: "assisted", review: "solo", scope: "solo", baseline: "solo" },
    { started, payment: "assisted", risk: "skipped", source: "solo", saveFollow: "solo", review: "missed", scope: "skipped" },
    { started, payment: "missed", follow: "passed", review: "skipped", baseline: "missed" },
  ];
  const result = idea.summary(sessions, now);
  assert.deepEqual(result.tasks, {
    payment: { solo: 1, assessed: 3 }, risk: { solo: 0, assessed: 1 },
    source: { solo: 1, assessed: 2 }, saveFollow: { solo: 1, assessed: 1 },
    review: { solo: 1, assessed: 2 }, scope: { solo: 1, assessed: 1 }, baseline: { solo: 1, assessed: 2 },
  });
  assert.equal(result.followed, 0);
  assert.equal(result.follows.attempts, 0);
  assert.equal(result.returned, 0);
  assert.equal(result.revisited, 0);
  const later = idea.summary([
    { started, follow: "assisted", returnVisit: "same" },
    { started, follow: "solo", returnVisit: "revisited" },
    { started, returnVisit: "unknown" },
    { started, returnVisit: "no" },
  ], now);
  assert.equal(later.followed, 2);
  assert.equal(later.follows.solo, 1);
  assert.equal(later.replied, 3);
  assert.equal(later.returned, 2);
  assert.equal(later.revisited, 1);
});

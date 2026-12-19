import assert from "node:assert/strict";
import test from "node:test";
import { cases, round } from "../src/lib/time-machine.ts";
import { caseKey, learningPrompt, practiceEntry, readJournal } from "../src/lib/practice-journal.ts";

function play(item = cases[0]) {
  const reveal = round(item, "final", true);
  assert.equal(reveal.step, "final");
  return practiceEntry([
    { choice: "Keep watching", note: "Check cash", report: round(item, "opening", true) },
    { choice: "Pass", note: "", report: round(item, "next", true) },
  ], reveal);
}

test("saved cases retain both calls and the three original filing snapshots, not the whole replay", () => {
  for (const item of cases) {
    const entry = play(item);
    const raw = JSON.stringify([entry]);
    assert.deepEqual(readJournal(raw), [entry]);
    assert.equal(caseKey(entry), item.ticker + ":" + item.opening.filed);
    assert.equal(entry.calls[0].note, "Check cash");
    assert.equal(entry.calls[1].choice, "Pass");
    assert.ok(!raw.includes(item.final.text));
    assert.deepEqual(entry.reports.map(r => [r.sales, r.profit, r.cash]),
      [item.opening.figures, item.next.figures, item.final.figures]);
  }
});

test("reflection compares only what was known at the second call, even if the outcome differs", () => {
  const entry = play();
  assert.match(learningPrompt(entry), /Sales fell in year one but operating cash flow rose/);
  entry.reports[2].sales = 0;
  entry.revenueLabel = "Net revenue";
  assert.match(learningPrompt(entry), /Net revenue fell in year one/);
  entry.reports[1].cash = -1;
  assert.match(learningPrompt(entry), /changed your mind/);
  entry.calls[1].choice = entry.calls[0].choice;
  assert.match(learningPrompt(entry), /would you have needed/);
});

test("missing, invalid and unsafe browser data cannot create broken cases or unsafe filing links", () => {
  for (const raw of [null, "bad", "{}", "[null]"]) assert.deepEqual(readJournal(raw), []);
  const entry = play();
  const unsafe = play();
  unsafe.reports[0].url = "javascript:alert(1)";
  const partial = { ...entry, calls: [] };
  assert.deepEqual(readJournal(JSON.stringify([unsafe, partial, entry])), [entry]);
});

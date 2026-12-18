import assert from "node:assert/strict";
import test from "node:test";
import { changedFigures, finishFollow, pendingFollow, prepareFollow, reasonStarter, type Follow } from "../src/lib/following.ts";
import type { ResearchQuestion } from "../src/lib/research-intent.ts";

const original: ResearchQuestion = {
  key: "operating_margin", label: "Operating margin", value: 18, unit: "percent",
  question: "Can margins hold up?", period: "quarterly", as_of: "2025-05-05",
  period_end: "2025-03-31", sources: [{ url: "https://www.sec.gov/Archives/example", filed_at: "2025-05-01", period_end: "2025-03-31" }],
};
const row: Follow = {
  ticker: "TEST", company_name: "Test", questions: [original], reviewed: [original],
  latest: [original], checked_at: "2025-05-05", created_at: "2025-05-05",
};

test("following distinguishes a new period or revision from repeat and missing checks", () => {
  assert.deepEqual(changedFigures(row), []);
  assert.deepEqual(changedFigures({ ...row, latest: [null] }), []);
  assert.deepEqual(changedFigures({ ...row, latest: [{ ...original, as_of: "2025-05-06" }] }), []);
  for (const latest of [{ ...original, value: 0 }, { ...original, period_end: "2025-06-30" }]) {
    assert.deepEqual(changedFigures({ ...row, latest: [latest] }), [{ prior: original, latest }]);
    assert.deepEqual(changedFigures({ ...row, latest: [latest], reviewed: [latest] }), []);
  }
});

test("a starter uses the selected figure and leaves the reason to the investor", () => {
  assert.equal(reasonStarter("TEST", [original]), "Operating margin was 18.0% for the quarter ending 31 Mar 2025. I own TEST because ");
});

test("auth continuation needs an unexpired intent in this tab, not just a URL", t => {
  let stored = "";
  const prior = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  t.after(() => {
    if (prior) Object.defineProperty(globalThis, "sessionStorage", prior);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    getItem: () => stored, setItem: (_key: string, value: string) => { stored = value; }, removeItem: () => { stored = ""; },
  } });
  const next = new URL(prepareFollow("TEST", [original], original.as_of), "https://penkeep.io");
  assert.equal(next.searchParams.get("as_of"), original.as_of);
  assert.ok(!next.toString().includes("margin"));
  const id = next.searchParams.get("follow")!;
  assert.equal(pendingFollow("OTHER", id), null);
  assert.equal(pendingFollow("TEST", "invalid"), null);
  assert.deepEqual(pendingFollow("TEST", id), [original]);
  stored = JSON.stringify({ ...JSON.parse(stored), at: Date.now() - 3_600_001 });
  assert.equal(pendingFollow("TEST", id), null);
  finishFollow();
  assert.equal(pendingFollow("TEST", id), null);
});

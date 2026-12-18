import assert from "node:assert/strict";
import test from "node:test";
import { clearResearch, readResearch, saveResearch, questionId, editQuestionsHref, metricValue, type CaseResearch } from "../src/lib/research-intent.ts";

const research: CaseResearch = {
  ticker: "NVDA",
  questions: [{
    key: "revenue_growth", label: "Sales growth", value: 12.25, unit: "percent",
    period: "quarterly", period_end: "2024-09-30", as_of: "2024-11-02",
    question: "Can sales keep growing?",
    sources: [{ url: "https://www.sec.gov/Archives/edgar/data/1/filing.htm", filed_at: "2024-11-01", period_end: "2024-09-30" }],
  }],
};

test("a research draft stays in the same tab, scoped to one ticker and one day", (t) => {
  const store = new Map<string, string>();
  const prior = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  t.after(() => {
    if (prior) Object.defineProperty(globalThis, "sessionStorage", prior);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    getItem: (key: string) => store.get(key),
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  } });
  assert.ok(saveResearch(research));
  assert.equal(readResearch("AMD"), null);
  assert.deepEqual(readResearch("nvda"), research);
  clearResearch("AMD");
  assert.deepEqual(readResearch("NVDA"), research);
  const key = [...store.keys()][0];
  store.set(key, JSON.stringify({ research, savedAt: Date.now() - 86_400_001 }));
  assert.equal(readResearch("NVDA"), null);
  store.set(key, "{invalid");
  assert.equal(readResearch("NVDA"), null);
  saveResearch(research);
  store.set(key, store.get(key)!.replace("https://www.sec.gov", "https://example.com"));
  assert.equal(readResearch("NVDA"), null);
  saveResearch(research);
  clearResearch("NVDA");
  assert.equal(store.size, 0);
});

test("different research dates and periods remain distinct even for the same metric", () => {
  const q = research.questions[0];
  assert.equal(editQuestionsHref(research), "/research/NVDA?as_of=2024-11-02&edit_questions=1#research-questions");
  assert.notEqual(questionId(q), questionId({ ...q, as_of: "2023-11-01" }));
  assert.notEqual(questionId(q), questionId({ ...q, period: "annual" }));
  assert.equal(metricValue(q), "+12.3%");
  assert.equal(metricValue({ ...q, value: 0 }), "0.0%");
});

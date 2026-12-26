import assert from "node:assert/strict";
import test from "node:test";
import {
  clearIdeaDrafts, comparisonPath, draftPath, ideaFigure, ideaSavePreview, readIdea, rememberIdea,
  requestIdeaSave, takeIdeaSave, type ResearchIdea,
} from "../src/lib/research-ideas.ts";
import type { ResearchSnapshot } from "../src/lib/research-report.ts";

const idea: ResearchIdea = {
  mode: "guide", question: "Who powers AI data centres?", title: "Electricity",
  explanation: "A data centre needs power and cooling.", counterpoint: "Connections take time.",
  companies: ["CEG", "ETN", "VRT"].map(ticker => ({
    ticker, name: ticker, role: "Supplier", check: "Check orders.", connection: "Equipment orders.",
  })),
};

test("private drafts survive a round trip, but a link alone cannot authorise saving", t => {
  const storage = new Map<string, string>();
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    setItem: (key: string, value: string) => storage.set(key, value),
    getItem: (key: string) => storage.get(key) ?? null,
    removeItem: (key: string) => storage.delete(key),
  } });
  t.after(() => { clearIdeaDrafts(); Reflect.deleteProperty(globalThis, "sessionStorage"); });
  const id = rememberIdea(idea);
  const next = draftPath(id) + "&save=1";
  assert.doesNotMatch(next, /AI|power|CEG/);
  assert.deepEqual(readIdea(id), idea);
  assert.equal(ideaSavePreview(next), null);
  assert.ok(requestIdeaSave(id));
  assert.deepEqual(ideaSavePreview(next), idea);
  assert.equal(takeIdeaSave("wrong-id"), false);
  assert.ok(takeIdeaSave(id));
  assert.equal(takeIdeaSave(id), false);
  const now = Date.now();
  t.mock.method(Date, "now", () => now + 3_600_000);
  assert.equal(readIdea(id), null);
  assert.equal(requestIdeaSave(id), false);
});

test("blocked storage still allows research, and signing out clears local drafts", () => {
  const id = rememberIdea(idea);
  assert.deepEqual(readIdea(id), idea);
  assert.equal(requestIdeaSave(id), false);
  clearIdeaDrafts();
  assert.equal(readIdea(id), null);
  assert.equal(comparisonPath(idea.companies), "/research/CEG?compare=ETN,VRT&measure=revenue_growth#compare");
});

test("sales must match the company, period and SEC sources", () => {
  const source = { filed_at: "2026-02-13", period_end: "2025-12-31", url: "https://www.sec.gov/Archives/example" };
  const report: ResearchSnapshot = {
    ticker: "CEG", period: "annual", as_of: "2026-03-01", period_end: source.period_end,
    status: "available", company_name: "Constellation", filed_at: source.filed_at, source_url: source.url,
    metrics: [{ key: "revenue", label: "Sales", value: 0, unit: "USD", sources: [source, source], definition: "", question: "" }],
  };
  assert.equal(ideaFigure(report, "CEG")?.metric.value, 0);
  assert.equal(ideaFigure(report, "CEG")?.sources.length, 1);
  assert.equal(ideaFigure(report, "VRT"), null);
  assert.equal(ideaFigure({ ...report, period_end: "2024-12-31" }, "CEG"), null);
  source.url = "https://www.sec.gov.example.org/Archives/example";
  assert.equal(ideaFigure(report, "CEG"), null);
});

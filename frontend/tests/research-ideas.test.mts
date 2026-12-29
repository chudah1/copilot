import assert from "node:assert/strict";
import test from "node:test";
import {
  clearIdeaDrafts, comparisonPath, differentSnapshot, draftPath, findIdeaDraft, ideaFigure, ideaSavePreview, readIdea, rememberIdea,
  ideaFeed, requestIdeaSave, takeIdeaSave, trackOptions, type ResearchIdea, type IdeaTrack,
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
  assert.equal(findIdeaDraft(idea.question), id);
  assert.equal(findIdeaDraft(idea.question + " in the UK"), null);
  const next = draftPath(id) + "&save=1";
  assert.doesNotMatch(next, /AI|power|CEG/);
  assert.deepEqual(readIdea(id), idea);
  assert.equal(ideaSavePreview(next), null);
  assert.ok(requestIdeaSave(id));
  assert.deepEqual(ideaSavePreview(next), { ...idea, configure: false });
  assert.deepEqual(ideaSavePreview(next + "&configure=1"), { ...idea, configure: true });
  assert.equal(takeIdeaSave("wrong-id"), false);
  assert.ok(takeIdeaSave(id));
  assert.equal(takeIdeaSave(id), false);
  const single: ResearchIdea = { ...idea, mode: "generated", companies: idea.companies.slice(0, 1) };
  const singleId = rememberIdea(single);
  assert.equal(findIdeaDraft(single.question), null, "don't reuse an unsigned outline for a fresh question");
  assert.ok(requestIdeaSave(singleId));
  assert.deepEqual(ideaSavePreview(draftPath(singleId) + "&save=1&configure=1"), { ...single, configure: true });
  const now = Date.now();
  t.mock.method(Date, "now", () => now + 3_600_000);
  assert.equal(readIdea(id), null);
  assert.equal(findIdeaDraft(idea.question), null);
  assert.equal(requestIdeaSave(id), false);
});

test("a single company opens its report, not an empty comparison", () => {
  assert.equal(comparisonPath(idea.companies.slice(0, 1)), "/research/CEG");
  assert.equal(comparisonPath(idea.companies.slice(0, 2)), "/research/CEG?compare=ETN&measure=revenue_growth#compare");
});

test("a repeated question cannot apply new selections to the old owner of a ticker", t => {
  t.after(clearIdeaDrafts);
  const answer = { ...idea, mode: "generated" as const, receipt: "signed",
    companies: [{ ...idea.companies[0], cik: "123" }] };
  const reassigned = { ...answer, companies: [{ ...answer.companies[0], cik: "456" }] };
  assert.deepEqual(readIdea(rememberIdea(answer)), answer);
  assert.ok(findIdeaDraft(answer.question));
  assert.ok(differentSnapshot(answer, reassigned));
  assert.ok(!differentSnapshot(answer, structuredClone(answer)));
  const invalid = { ...answer, companies: [{ ...answer.companies[0], cik: "0" }] };
  assert.equal(readIdea(rememberIdea(invalid)), null);
});

const news = {
  ...idea, mode: "web", checked_on: "2026-12-28",
  sources: [{ title: "Power demand", url: "https://news.example.org/reports/energy" }],
} as const satisfies ResearchIdea;
const filing = {
  ...idea, mode: "filing", checked_on: "2026-12-28",
  sources: [{ title: "Annual report", url: "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/0000000001-26-000001-index.htm" }],
} as const satisfies ResearchIdea;
const market = {
  ...idea, mode: "market", checked_on: "2026-12-28",
  sources: [{ title: "Alpha Vantage daily prices", url: "https://www.alphavantage.co/documentation/#dailyadj" }],
} as const satisfies ResearchIdea;

test("a fresh ask never reuses dated answers, but drafts still reopen with their sources", t => {
  t.after(clearIdeaDrafts);
  for (const item of [news, filing, market]) {
    const answer = { ...item, receipt: "opaque.receipt-" + item.mode };
    const id = rememberIdea(answer);
    assert.deepEqual(readIdea(id), answer);
    assert.equal(findIdeaDraft(answer.question), null);
    assert.equal(differentSnapshot(answer, structuredClone(answer)), false);
    assert.equal(differentSnapshot(answer, { ...answer, checked_on: "2026-12-27" }), true);
    assert.equal(differentSnapshot(answer, { ...answer, explanation: "Earlier results" }), true);
    assert.equal(differentSnapshot(answer, idea), true);
  }
});

test("malformed or unsafe citations in a stored answer cannot be opened", t => {
  t.after(clearIdeaDrafts);
  const link = (url: string) => [{ url, title: "Announcement" }];
  for (const answer of [
    { ...news, checked_on: "2026-02-30" }, { ...news, sources: [] },
    { ...news, sources: Array(7).fill(news.sources[0]) },
    { ...filing, sources: news.sources },
    { ...market, sources: news.sources },
    { ...market, sources: [...market.sources, ...market.sources] },
    { ...market, sources: link(market.sources[0].url + "extra") },
    { ...filing, sources: link(filing.sources[0].url.replace(".gov", ".gov.example.org")) },
    ...["javascript:alert(1)", "http://example.org", "https://127.0.0.1/", "https://test.localhost/",
      "https://www.sec.gov@evil.example.org/secret", "https://site.test:8000/path"].map(url => ({ ...news, sources: link(url) })),
  ]) {
    const id = rememberIdea(answer);
    assert.equal(readIdea(id), null);
    assert.equal(requestIdeaSave(id), false);
  }
});

test("drafts still require at least one company and at most three", t => {
  t.after(clearIdeaDrafts);
  for (const companies of [[], [...idea.companies, { ...idea.companies[0], ticker: "EXTRA" }]]) {
    assert.equal(readIdea(rememberIdea({ ...idea, companies })), null);
  }
});

test("blocked storage still allows research, and signing out clears local drafts", () => {
  const id = rememberIdea(idea);
  assert.equal(findIdeaDraft(idea.question), id);
  assert.deepEqual(readIdea(id), idea);
  assert.equal(requestIdeaSave(id), false);
  clearIdeaDrafts();
  assert.equal(findIdeaDraft(idea.question), null);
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
  assert.equal(trackOptions("CEG", report)[0]?.value, 0);
  assert.deepEqual(trackOptions("CEG", { ...report, period: "quarterly" }), []);
  assert.deepEqual(trackOptions("ETN", report), []);
  assert.deepEqual(trackOptions("CEG", { ...report, period_end: "2024-12-31" }), []);
  assert.equal(ideaFigure(report, "CEG")?.sources.length, 1);
  assert.equal(ideaFigure(report, "VRT"), null);
  assert.equal(ideaFigure({ ...report, period_end: "2024-12-31" }, "CEG"), null);
  source.url = "https://www.sec.gov.example.org/Archives/example";
  assert.equal(ideaFigure(report, "CEG"), null);
  assert.deepEqual(trackOptions("CEG", report), []);
});

test("idea updates come first, including unread changes from before a filing outage", () => {
  const checked_at = "2026-04-01T09:00:00Z";
  const initial: IdeaTrack["reviewed"] = {
    key: "revenue", label: "Revenue", unit: "USD", period: "annual", period_end: "2025-12-31",
    value: 100, as_of: "2026-03-01", question: "How much did it sell?",
    sources: [{ url: "https://www.sec.gov/Archives/example", filed_at: "2026-02-01", period_end: "2025-12-31" }],
  };
  const same = { ticker: "CEG", reviewed: initial, latest: { ...initial, period_end: "2026-12-31" }, checked_at };
  const gap = { ...same, latest: null, failed_at: checked_at };
  const changed = { ...gap, latest: { ...initial, value: 120 } };
  const saved = (id: string, tracks: IdeaTrack[]) => ({ id, tracks, idea, created_at: checked_at });
  const rows = [saved("saved", []), saved("quiet", [same]), saved("gap", [gap]), saved("alert", [changed])];
  const feed = ideaFeed(rows);
  const [paused] = ideaFeed([{ ...saved("paused", []), unverified_tickers: ["CEG"] }]);
  assert.equal(paused.gap, true);
  assert.deepEqual(paused.changes, []);
  assert.deepEqual(feed.map(({ row, changes, gap }) => [row.id, changes.length, gap]), [
    ["alert", 1, true], ["gap", 0, true], ["quiet", 0, false], ["saved", 0, false],
  ]);
  assert.deepEqual(trackOptions("CEG", undefined, changed), [changed.latest]);
  assert.deepEqual(trackOptions("CEG", undefined, gap), [initial]);
});

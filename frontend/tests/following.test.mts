import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { changedFigures, comparedValues, featuredChange, figureUpdate, followingFeed, finishFollow, followPreview, pendingFollow, prepareFollow, quietComparison, type Follow } from "../src/lib/following.ts";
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

test("the feed counts companies, not figures, and keeps missing checks out of review", () => {
  const next = { ...original, value: 20, period_end: "2025-06-30" };
  const changed = { ...row, ticker: "NEW", questions: [original, original], reviewed: [original, original], latest: [next, next] };
  const missing = { ...row, ticker: "MISSING", latest: [null] };
  const feed = followingFeed([missing, changed, row]);
  assert.deepEqual(feed.all.map(item => item.row.ticker), ["NEW", "MISSING", "TEST"]);
  assert.equal(feed.updates.length, 1);
  assert.equal(feed.updates[0].changes.length, 2);
  assert.equal(followingFeed([{ ...changed, reviewed: changed.latest }]).updates.length, 0);
});

test("revisions and new periods with the same value are distinct", () => {
  assert.equal(figureUpdate(original, { ...original, value: 0 }), "Revised figure");
  const next = { ...original, period_end: "2025-06-30" };
  assert.equal(figureUpdate(original, next), "New period · unchanged");
  assert.equal(figureUpdate(original, { ...next, value: 21 }), "New quarter");
});

test("the homepage prefers an actual change over an unchanged new period and uses the last review", () => {
  const unchanged = { ...row, latest: [{ ...original, period_end: "2025-06-30" }] };
  const prior = { ...original, value: 16 };
  const revised = { ...row, ticker: "NEXT", company_name: "NextDecade Corporation", reviewed: [prior] };
  assert.deepEqual(featuredChange(followingFeed([unchanged, revised])), {
    ticker: "NEXT", name: "NextDecade Corporation", prior, latest: original,
  });
  assert.equal(featuredChange(followingFeed([{ ...revised, company_name: " " }]))?.name, "NEXT");
  assert.equal(featuredChange(followingFeed([unchanged]))?.ticker, row.ticker);
  assert.equal(featuredChange(followingFeed([row])), undefined);
});

test("quiet comparisons never displace a filing update or invent a match", () => {
  const visa = { ...row, ticker: "V" };
  const update = { ...row, latest: [{ ...original, value: 19 }] };
  assert.equal(quietComparison(followingFeed([visa, update]), 0), null);
  assert.equal(quietComparison(followingFeed([{ ...visa, latest: [null] }, row]), 0), null);
  assert.equal(quietComparison(followingFeed([]), 0), null);
  const read = { ...update, reviewed: update.latest };
  assert.equal(quietComparison(followingFeed([read, visa]), 0)?.href, "/research/V?compare=MA&measure=net_income#compare");
});

test("quiet comparisons rotate pairs, not duplicate tickers, and open the matching measure", () => {
  const visa = { ...row, ticker: "V", latest: [{ ...original, key: "revenue_growth" }] };
  const mastercard = { ...visa, ticker: "MA" };
  const netflix = { ...row, ticker: "NFLX", latest: [{ ...original, key: "free_cash_flow" }] };
  const feed = followingFeed([visa, mastercard, netflix]);
  assert.deepEqual(quietComparison(feed, 0), {
    question: "How did sales growth compare at Visa and Mastercard?",
    href: "/research/V?compare=MA&measure=revenue_growth#compare",
  });
  assert.equal(quietComparison(feed, 1)?.href, "/research/NFLX?compare=COST&measure=free_cash_flow#compare");
  assert.match(quietComparison(feed, 1)!.question, /Netflix and Costco/);
  assert.deepEqual(quietComparison(feed, 2), quietComparison(feed, 0));
  assert.equal(quietComparison(followingFeed([mastercard]), 0)?.href, "/research/MA?compare=V&measure=revenue_growth#compare");
});

test("comparisons reveal small revisions without expanding ordinary figures", () => {
  const prices = { ...original, key: "net_income", unit: "USD" as const, value: 1_700_000_000 };
  assert.deepEqual(comparedValues(prices, { ...prices, value: 1_700_050_000 }), ["$1,700,000,000", "$1,700,050,000"]);
  assert.deepEqual(comparedValues(prices, { ...prices, value: 2e9 }), ["$1.7B", "$2B"]);
  assert.deepEqual(comparedValues({ ...original, value: 12.01 }, { ...original, value: 12.04 }), ["12.01%", "12.04%"]);
  const ratio = { ...original, unit: "ratio" as const, value: 1.231 };
  assert.deepEqual(comparedValues(ratio, { ...ratio, value: 1.232 }), ["1.231×", "1.232×"]);
  assert.deepEqual(comparedValues(original, original), ["18.0%", "18.0%"]);
});

function mockTab(t: TestContext) {
  const tab = { stored: "" };
  const prior = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  t.after(() => {
    if (prior) Object.defineProperty(globalThis, "sessionStorage", prior);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    getItem: () => tab.stored, setItem: (_key: string, value: string) => { tab.stored = value; }, removeItem: () => { tab.stored = ""; },
  } });
  return tab;
}

test("auth preview keeps the report period and date in the URL but the questions in this tab", t => {
  const tab = mockTab(t);
  const next = prepareFollow("TEST", [original], original.as_of, "quarterly");
  const url = new URL(next, "https://penkeep.io");
  const id = url.searchParams.get("follow")!;
  assert.match(id, /^[a-f0-9-]{36}$/);
  assert.deepEqual(Object.fromEntries(url.searchParams), { follow: id, as_of: original.as_of, period: "quarterly" });
  assert.equal(url.hash, "");
  assert.deepEqual(followPreview(next), { ticker: "TEST", questions: [original] });
  assert.equal(followPreview("/research/TEST?period=quarterly"), null);
  assert.equal(followPreview("https://example.com" + next), null);
  assert.equal(pendingFollow("OTHER", id), null);
  assert.equal(pendingFollow("TEST", "invalid"), null);
  tab.stored = "";
  assert.deepEqual(followPreview(next), { ticker: "TEST", questions: null });
});

test("a pending follow expires at exactly one hour and cannot start in the future", t => {
  mockTab(t);
  const start = Date.now();
  let now = start;
  t.mock.method(Date, "now", () => now);
  const next = prepareFollow("TEST", [original], "");
  now = start - 1;
  assert.equal(followPreview(next)?.questions, null);
  now = start + 3_599_999;
  assert.deepEqual(followPreview(next)?.questions, [original]);
  now++;
  assert.equal(followPreview(next)?.questions, null);
});

test("invalid selections cannot be prepared or resumed from storage", t => {
  const tab = mockTab(t);
  const next = prepareFollow("TEST", [original], "");
  const draft = JSON.parse(tab.stored);
  for (const questions of [[], [original, original], [{ ...original, question: "  " }], [{ ...original, sources: [] }]]) {
    assert.throws(() => prepareFollow("TEST", questions, ""), /Choose/);
    tab.stored = JSON.stringify({ ...draft, questions });
    assert.equal(followPreview(next)?.questions, null);
  }
});

test("completion of an earlier save cannot erase a newer intent for the same company", t => {
  mockTab(t);
  const prepare = () => new URL(prepareFollow("TEST", [original], ""), "https://penkeep.io").searchParams.get("follow")!;
  const older = prepare();
  const newer = prepare();
  finishFollow(older);
  assert.deepEqual(pendingFollow("TEST", newer), [original]);
  finishFollow(newer);
  assert.equal(pendingFollow("TEST", newer), null);
});

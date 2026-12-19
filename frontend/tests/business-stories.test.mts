import assert from "node:assert/strict";
import test from "node:test";
import { getStory, relatedStories, stories, storyMatches, storyQuestion, topics, type StoryReport } from "../src/lib/business-stories.ts";

test("story discovery supports ticker, topic, company and plain-language search", () => {
  const results = (query: string) => stories.filter(story => storyMatches(story, query)).map(item => item.ticker);
  for (const story of stories) {
    assert.deepEqual(results(story.ticker.toLowerCase()), [story.ticker]);
    assert.ok(results(story.company).includes(story.ticker));
    assert.ok(results(story.topic).includes(story.ticker));
  }
  assert.deepEqual(results("  Mcdonald's  "), ["MCD"]);
  assert.deepEqual(results("MA"), ["V"]);
  assert.deepEqual(results("Mastercard"), ["V"]);
  assert.deepEqual(results("gift card"), ["SBUX"]);
  assert.deepEqual(results("How does Nvidia make money?"), ["NVDA"]);
  assert.deepEqual(results("AWS"), ["AMZN"]);
  assert.deepEqual(results("no matches here"), []);
});

test("stories have unique routes and relevant next reads", () => {
  assert.equal(new Set(stories.map(item => item.slug)).size, stories.length);
  assert.deepEqual(new Set(stories.map(item => item.topic)), new Set(topics));
  for (const story of stories) {
    const next = relatedStories(story);
    assert.ok(next.length && next.every(item => item.slug !== story.slug && item.topic === story.topic));
    if (story.compare) assert.match(story.compare.source, /^https:\/\/www\.sec\.gov\/Archives\//);
  }
});

test("story links, answers, charts and filing sources match the catalogue", () => {
  for (const story of stories) {
    assert.match(story.slug, /^[a-z0-9-]+$/);
    assert.equal(getStory(story.slug), story);
    assert.ok(story.choices[story.answer]);
    assert.match(story.source, /^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/\d+\/\d+\/.+\.htm$/);
    assert.ok(story.chart.values.length >= 2);
    assert.ok(story.chart.values.every(([, n]) => n > 0 && (story.chart.unit !== "%" || n <= 100)));
    assert.ok(story.watch.question.length <= 300);
  }
  assert.equal(getStory("missing"), undefined);
});

const story = stories[0];
const metric = {
  key: story.watch.key, label: "Operating profit", unit: "USD" as const, value: 0,
  sources: [{ url: "https://www.sec.gov/Archives/example", period_end: "2026-06-30", filed_at: "2026-07-31" }],
};
const report: StoryReport = {
  ticker: story.ticker, period: "ttm", status: "available", as_of: "2026-08-01", period_end: "2026-06-30",
  metrics: [{ ...metric, key: "revenue", value: 42 }, metric],
};

test("the story supplies the question but the latest filing supplies the value and dates", () => {
  assert.deepEqual(storyQuestion(story, report), {
    ...metric, question: story.watch.question, period: "ttm", as_of: report.as_of, period_end: report.period_end,
  });
});

test("a missing or incompatible figure cannot turn into a default company follow", () => {
  for (const change of [
    { ticker: "OTHER" }, { status: "unsupported" }, { period: "annual" }, { period_end: null },
    { metrics: [] }, { metrics: [{ ...metric, sources: [] }] }, { metrics: [{ ...metric, value: null }] },
  ]) assert.equal(storyQuestion(story, { ...report, ...change }), null);
});

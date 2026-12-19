import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { destination, index } from "../scripts/digest-stories.mts";
import { stories, topics } from "../src/lib/business-stories.ts";
import { discoverStories, readGuestTopics } from "../src/lib/story-discovery.ts";
import { weeklyChallenge } from "../src/lib/weekly-challenge.ts";

const follow = (ticker: string, ...keys: string[]) => ({ ticker, questions: keys.map(key => ({ key })) });

test("the digest worker ships the same stories and connections as discovery", () => {
  assert.deepEqual(JSON.parse(readFileSync(destination, "utf8")), index, "Run node scripts/digest-stories.mts from frontend");
});

test("new visitors and unknown interests get editorial defaults, not made-up reasons", () => {
  for (const raw of [null, "broken", "{}", '["Other"]']) assert.deepEqual(readGuestTopics(raw), []);
  assert.deepEqual(readGuestTopics('["Retail",null,"Retail","Other"]'), ["Retail"]);
  assert.deepEqual(discoverStories([], [], 1), []);
  assert.deepEqual(discoverStories([], [follow("TEST", "unknown")], 1), []);
});

test("each topic rotates its lead on Monday UTC, without changing the catalogue", () => {
  const monday = Date.parse("2026-12-21T00:00:00Z");
  for (const topic of topics) {
    const matching = (now: number) => discoverStories([topic], [], weeklyChallenge(now).weekIndex);
    assert.deepEqual(matching(monday), matching(monday + 86400000));
    assert.notEqual(matching(monday)[0].story.slug, matching(monday - 1)[0].story.slug);
    assert.deepEqual(new Set(matching(monday).map(p => p.story)), new Set(stories.filter(s => s.topic === topic)));
  }
});

test("chosen topics come first, followed by related businesses and then shared figures", () => {
  const picks = discoverStories(["Subscriptions"], [follow("NVDA", "revenue_growth")], 0);
  assert.ok(picks.slice(0, 3).every(p => p.story.topic === "Subscriptions"));
  assert.equal(picks[3].story.ticker, "AMZN");
  assert.equal(picks[3].reason, "Cloud computing · You follow Nvidia");
  assert.equal(picks[4].reason, "You track sales growth at NVDA");
  assert.ok(!picks.some(p => p.story.ticker === "NVDA"));
  assert.equal(new Set(picks.map(p => p.story.slug)).size, picks.length);
});

test("comparison stories recognise both companies, and every story has a discovery path", () => {
  const picks = discoverStories([], [follow("MA")], 0);
  assert.ok(picks.some(p => p.story.ticker === "UBER" && p.reason.includes("Mastercard")));
  for (const story of stories) {
    const related = discoverStories([], [follow(story.ticker)], 0);
    assert.ok(related.length && related.every(p => p.story !== story));
  }
});

test("an unlisted company matches by the chosen figure, not a guessed industry", () => {
  const picks = discoverStories([], [follow("TEST", "operating_margin")], 0);
  assert.ok(picks.length && picks.every(p => p.reason === "You track operating margin at TEST"));
});

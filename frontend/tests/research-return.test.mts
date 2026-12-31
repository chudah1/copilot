import assert from "node:assert/strict";
import test from "node:test";
import type { Follow } from "../src/lib/following.ts";
import type { SavedIdea } from "../src/lib/research-ideas.ts";
import type { ResearchQuestion } from "../src/lib/research-intent.ts";
import { chooseResearchReturn } from "../src/lib/research-return.ts";

const checked = "2026-06-11T09:00:00Z";
const now = Date.parse("2026-06-11T12:00:00Z");
const prior: ResearchQuestion = {
  key: "operating_margin", label: "Operating margin", question: "Are margins holding up?",
  value: 14, unit: "percent", period: "quarterly", period_end: "2026-03-31", as_of: "2026-05-01",
  sources: [{ filed_at: "2026-05-01", period_end: "2026-03-31", url: "https://www.sec.gov/Archives/data" }],
};
const latest = { ...prior, value: 16 };
const company: Follow = {
  ticker: "XYZ", company_name: "Example", checked_at: checked, created_at: "2026-05-12T07:00:00Z",
  questions: [prior], reviewed: [prior], latest: [latest],
};
const saved: SavedIdea = {
  id: "a/b", created_at: "2026-06-10T17:00:00Z",
  idea: {
    question: "Who benefits from lower energy costs?", title: "Energy costs",
    explanation: "", counterpoint: "", mode: "guide",
    companies: [{ ticker: "ABC", name: "Alpha", role: "", connection: "", check: "" }],
  },
};
const track = { ticker: "ABC", reviewed: prior, latest, checked_at: checked };

test("puts the most recently verified unread change first across ideas and companies", () => {
  const idea = { ...saved, tracks: [track] };
  const earlier = { ...company, checked_at: "2026-06-11T10:30:00+02:00" };
  assert.deepEqual(chooseResearchReturn([idea], [earlier], now), {
    kind: "update", idea, name: "Alpha", question: saved.idea.question, href: "/research/ideas?id=a%2Fb",
    prior, latest, checkedAt: checked, gap: false,
  });
  const later = { ...company, checked_at: "2026-06-11T10:00:00Z" };
  assert.deepEqual(chooseResearchReturn([idea], [earlier, later], now), {
    kind: "update", company: later, name: "Example", question: prior.question, href: "/research?company=XYZ",
    prior, latest, checkedAt: later.checked_at, gap: false,
  });
});

test("a failed, incomplete or unverifiable check is a gap, never a fresh update or an all-clear", () => {
  const quiet = { ...company, latest: [prior] };
  for (const row of [
    { ...company, failed_at: "2026-06-11T11:00:00Z" },
    { ...quiet, failed_at: "2026-06-11T11:00:00Z" },
    { ...quiet, latest: [] }, { ...quiet, latest: [null] }, { ...quiet, reviewed: [] },
    { ...quiet, latest: [{ ...latest, sources: [] }] }, { ...quiet, latest: [{ ...latest, unit: "USD" as const }] },
    { ...quiet, latest: [{ ...latest, label: "Different measure" }] },
    { ...quiet, questions: [{ ...prior, key: "cash_flow", question: "What happened to cash flow?" }] },
    { ...quiet, latest: [{ ...latest, period_end: "2025-12-31" }] },
  ]) {
    const result = chooseResearchReturn([saved], [row], now);
    assert.equal(result?.kind, "gap");
    assert.equal(result?.gap, true);
    assert.equal(result?.latest, undefined);
    assert.equal(result?.company, row);
  }
  for (const idea of [
    { ...saved, unverified_tickers: ["ABC"] },
    { ...saved, tracks: [{ ...track, latest: null }] },
    { ...saved, tracks: [{ ...track, reviewed: null as unknown as ResearchQuestion }] },
    { ...saved, tracks: [{ ...track, failed_at: checked }] },
    { ...saved, tracks: [track], unverified_tickers: ["ABC"] },
  ]) {
    assert.equal(chooseResearchReturn([idea], [quiet], now)?.kind, "gap");
    assert.equal(chooseResearchReturn([idea], [company], now)?.kind, "update");
  }
});

test("requires a real recent check time; preserves the time of a stale check without calling it quiet", () => {
  const quiet = { ...company, latest: [prior] };
  for (const checked_at of ["", "not a date", "2026-06-11", "2026-06-11T15:00:00Z"]) {
    const result = chooseResearchReturn([], [{ ...quiet, checked_at }], now);
    assert.equal(result?.kind, "gap");
    assert.equal(result?.checkedAt, undefined);
  }
  const checked_at = "2026-06-09T12:00:00Z";
  const idea = { ...saved, tracks: [{ ...track, latest: prior, checked_at }] };
  assert.equal(chooseResearchReturn([idea], [], now)?.kind, "quiet");
  const result = chooseResearchReturn([idea], [], now + 1);
  assert.equal(result?.kind, "gap");
  assert.equal(result?.checkedAt, checked_at);
});

test("shows saved-only research without claiming a check, and resumes by save date on quiet days", () => {
  assert.equal(chooseResearchReturn([], [], now), null);
  const quiet = { ...company, latest: [prior] };
  const recent = { ...quiet, created_at: "2026-06-11T07:00:00Z" };
  const result = chooseResearchReturn([saved], [quiet], now);
  assert.equal(result?.kind, "saved");
  assert.equal(result?.gap, false);
  assert.equal(result?.checkedAt, undefined);
  assert.equal(result?.question, saved.idea.question);
  assert.equal(chooseResearchReturn([saved], [recent], now)?.company, recent);
  const checked_at = "2026-06-11T05:00:00Z";
  const newerPeriod = { ...prior, period_end: "2026-04-30" };
  const idea = { ...saved, tracks: [{ ...track, latest: prior }, { ...track, checked_at, latest: newerPeriod }] };
  const resumed = chooseResearchReturn([idea], [quiet], now);
  assert.equal(resumed?.kind, "quiet");
  assert.equal(resumed?.checkedAt, checked_at);
  assert.equal(resumed?.idea, idea);
});

test("a verified figure can still win when other parts of the same research are unavailable", () => {
  const idea = { ...saved, tracks: [track, { ...track, ticker: "DEF", latest: null }] };
  const result = chooseResearchReturn([idea], [], now);
  assert.equal(result?.kind, "update");
  assert.equal(result?.name, "Alpha");
  assert.equal(result?.gap, true);
  const other = { ...prior, key: "revenue_growth", question: "Are sales rising?" };
  const changed = { ...other, value: 20 };
  const row = {
    ...company, questions: [prior, other], reviewed: [prior, { ...other, question: "Another version" }],
    latest: [{ ...prior, period_end: "2026-04-30" }, changed],
  };
  const picked = chooseResearchReturn([], [row], now);
  assert.equal(picked?.question, other.question);
  assert.equal(picked?.latest, changed);
  assert.equal(chooseResearchReturn([], [{ ...row, latest: [row.latest[0], null] }], now)?.gap, true);
  assert.equal(chooseResearchReturn([], [{ ...row, latest: [row.latest[0], other] }], now)?.kind, "update");
});

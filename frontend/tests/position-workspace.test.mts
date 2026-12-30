import test from "node:test";
import assert from "node:assert/strict";

import {
  currentCaseEvents,
  loadPositionWorkspace,
  savePositionCase,
  selectActiveThesis,
  selectLatestInvalidatedThesis,
} from "../src/lib/position-workspace.ts";
import { ApiError } from "../src/lib/errors.ts";
import { draftAssistance } from "../src/lib/ai-assisted-thesis.ts";
import type { Holding, HoldingPulse, MonitoringEvent, Thesis } from "../src/types/index.ts";

function holding(id = "holding-1"): Holding {
  return {
    id,
    ticker: "TEST",
    name: "Test Holding",
    exchange: null,
    quantity: 1,
    average_cost_basis: 100,
    average_cost_native: null,
    currency: "GBP",
    current_price: 100,
    current_value: 100,
    sector: null,
    geography: null,
    asset_class: null,
    last_updated_at: "2026-07-17T12:00:00Z",
  };
}

function thesis(id: string, status: Thesis["status"], updatedAt = "2026-07-10T12:00:00Z"): Thesis {
  return {
    id,
    holding_id: "holding-1",
    status,
    thesis_kind: "company",
    why_own_it: "Recurring revenue should compound.",
    must_remain_true: "Retention remains high.",
    what_would_change_my_mind: "Retention falls below 90%.",
    confidence: "medium",
    review_cadence_days: 30,
    ai_summary: null,
    interpretation: { monitorability: "high" },
    source: "user",
    created_at: "2026-01-01T12:00:00Z",
    updated_at: updatedAt,
    invalidated_at: status === "invalidated" ? updatedAt : null,
    invalidation_reason: null,
  };
}

function pulse(): HoldingPulse {
  return {
    holding_id: "holding-1",
    ticker: "TEST",
    name: "Test Holding",
    pulse_status: "intact",
    pulse_basis: "none",
    reason: "Nothing meaningful changed.",
    assumption_label: null,
    latest_event_summary: null,
    days_since_thesis_update: 7,
    has_thesis: true,
    latest_event_at: null,
    urgency_score: 0,
    pnl_pct: null,
    last_checked_at: null,
    recent_event_count: 0,
    unresolved_event_count: 0,
    sources_count: null,
  };
}

function reader(routes: Record<string, unknown>) {
  const requests: string[] = [];
  return {
    requests,
    async get<T>(path: string): Promise<T> {
      requests.push(path);
      const value = routes[path];
      if (value instanceof Error) throw value;
      if (!(path in routes)) throw new Error(`Unexpected request: ${path}`);
      return value as T;
    },
  };
}

test("loads one position workspace and selects its related records", async () => {
  const active = thesis("thesis-active", "active");
  const fake = reader({
    "/api/portfolio/holdings": [holding()],
    "/api/theses/holding/holding-1": [active],
    "/api/monitoring/holdings/holding-1/events": [],
    "/api/portfolio/holdings/holding-1/conviction-log": { entries: [] },
    "/api/portfolio/upcoming-earnings": [{ holding_id: "holding-1", ticker: "TEST", name: "Test", report_date: "2026-07-25", days_until: 8 }],
    "/api/onboarding/state": new Error("optional"),
    "/api/monitoring/gaps": [],
    "/api/portfolio/pulse": { pulses: [pulse()], next_digest_at: null },
    "/api/monitoring/holdings/holding-1/reviewed": [],
    "/api/monitoring/holdings/holding-1/supporting": [],
    "/api/theses/thesis-active/decomposition": { status: "ready", message: null, decomposition: null },
  });

  const result = await loadPositionWorkspace(fake, "TEST");
  assert.equal(result.holding?.id, "holding-1");
  assert.equal(result.activeThesis?.id, "thesis-active");
  assert.equal(result.pulse?.holding_id, "holding-1");
  assert.equal(result.upcomingEarnings?.days_until, 8);
  assert.equal(result.onboardingState, null);
  assert.ok(fake.requests.includes("/api/theses/thesis-active/decomposition"));
});

test("returns an empty snapshot without position-specific requests for an unknown ticker", async () => {
  const fake = reader({ "/api/portfolio/holdings": [holding()] });
  const result = await loadPositionWorkspace(fake, "MISSING");
  assert.equal(result.holding, null);
  assert.deepEqual(result.theses, []);
  assert.deepEqual(fake.requests, ["/api/portfolio/holdings"]);
});

test("turns a decomposition failure into workspace state", async () => {
  const active = thesis("thesis-active", "active");
  const fake = reader({
    "/api/portfolio/holdings": [holding()],
    "/api/theses/holding/holding-1": [active],
    "/api/monitoring/holdings/holding-1/events": [],
    "/api/portfolio/holdings/holding-1/conviction-log": null,
    "/api/portfolio/upcoming-earnings": [],
    "/api/onboarding/state": null,
    "/api/monitoring/gaps": [],
    "/api/portfolio/pulse": null,
    "/api/monitoring/holdings/holding-1/reviewed": [],
    "/api/monitoring/holdings/holding-1/supporting": [],
    "/api/theses/thesis-active/decomposition": new Error("Coverage service unavailable"),
  });
  const result = await loadPositionWorkspace(fake, "TEST");
  assert.equal(result.decompositionEnvelope?.status, "failed");
  assert.equal(result.decompositionEnvelope?.message, "Coverage service unavailable");
});

test("does not let a hanging optional request block the workspace", async () => {
  const active = thesis("thesis-active", "active");
  const never = new Promise<never>(() => {});
  const fake = reader({
    "/api/portfolio/holdings": [holding()],
    "/api/theses/holding/holding-1": [active],
    "/api/monitoring/holdings/holding-1/events": [],
    "/api/portfolio/holdings/holding-1/conviction-log": null,
    "/api/portfolio/upcoming-earnings": never,
    "/api/onboarding/state": null,
    "/api/monitoring/gaps": [],
    "/api/portfolio/pulse": null,
    "/api/monitoring/holdings/holding-1/reviewed": [],
    "/api/monitoring/holdings/holding-1/supporting": [],
    "/api/theses/thesis-active/decomposition": null,
  });

  const result = await loadPositionWorkspace(fake, "TEST", { optionalTimeoutMs: 10 });
  assert.equal(result.holding?.id, "holding-1");
  assert.equal(result.upcomingEarnings, null);
});

test("workspace selectors keep active and historical cases distinct", () => {
  const old = thesis("old", "invalidated", "2026-06-01T12:00:00Z");
  const recent = thesis("recent", "invalidated", "2026-07-01T12:00:00Z");
  const active = thesis("active", "needs_review");
  assert.equal(selectActiveThesis([old, active, recent])?.id, "active");
  assert.equal(selectLatestInvalidatedThesis([old, active, recent])?.id, "recent");
  assert.equal(selectActiveThesis([{ ...old, status: "active" }]), undefined);
});

test("only current evidence can trigger a position prompt, not an invalidated or earlier version", () => {
  const current = { ...thesis("new", "active"), case_changed_at: "2026-07-08T00:00:00Z" };
  const events = [
    { thesis_id: "old", created_at: current.updated_at },
    { thesis_id: "new", created_at: current.created_at },
    { thesis_id: "new", created_at: current.case_changed_at },
  ] as MonitoringEvent[];
  assert.deepEqual(currentCaseEvents(events, current), [events[2]]);
  assert.deepEqual(currentCaseEvents(events, undefined), []);
});

test("preloaded wording never carries stale AI hints into a replacement or manual rewrite", () => {
  const original = { ...thesis("old", "active"), ai_summary: "Old summary", source: "ai_assisted" as const };
  const draft = { ...original, must_remain_true: "New condition" };
  const suggestion = {
    why_own_it: draft.why_own_it, must_remain_true: draft.must_remain_true,
    what_would_change_my_mind: "Revised threshold", ai_summary: "Fresh summary",
    interpretation: { watch_hints: ["Revised threshold"] }, source: "ai_assisted" as const,
  };
  assert.equal(draftAssistance(original, original, null).ai_summary, "Old summary");
  assert.equal(draftAssistance(original, { ...original, status: "invalidated" }, null).interpretation, null);
  assert.deepEqual(draftAssistance(draft, original, null), { ai_summary: null, interpretation: null, source: "user" });
  assert.equal(draftAssistance(suggestion, original, suggestion).ai_summary, "Fresh summary");
  assert.equal(draftAssistance(draft, original, suggestion).interpretation, null);
});

test("a create conflict leaves the winning case untouched and the original draft intact", async () => {
  const calls: string[] = [];
  const draft = Object.freeze({ why_own_it: "My unsaved reason" });
  const conflict = new ApiError(409, "A current thesis already exists for this holding");
  const writer = {
    async post(path: string, body: unknown): Promise<never> {
      calls.push(path);
      assert.deepEqual(body, { ...draft, holding_id: "holding-1" });
      throw conflict;
    },
    async put(): Promise<never> { assert.fail("must not overwrite the competing case"); },
  };
  await assert.rejects(savePositionCase(writer, "holding-1", undefined, undefined, draft), conflict);
  assert.deepEqual(calls, ["/api/theses"]);
  assert.equal(draft.why_own_it, "My unsaved reason");
});

test("edits submit the exact original version; a rejected edit is never retried", async () => {
  const base = thesis("active", "active", "2026-07-12T14:00:00.123456+00:00");
  const draft = { why_own_it: "My revision" };
  const conflict = new ApiError(409, "Updated elsewhere");
  const calls: unknown[] = [];
  const writer = {
    async post(): Promise<never> { assert.fail("an edit must not create a case"); },
    async put(path: string, body: unknown): Promise<never> {
      calls.push([path, body]);
      throw conflict;
    },
  };
  await assert.rejects(savePositionCase(writer, base.holding_id, base, base, draft), conflict);
  assert.deepEqual(calls, [["/api/theses/active", { ...draft, expected_updated_at: base.updated_at }]]);
});

test("refreshing a draft cannot silently retarget it to a newer version or different case", async () => {
  const base = thesis("active", "active");
  const writer = {
    async post(): Promise<never> { assert.fail("unexpected create"); },
    async put(): Promise<never> { assert.fail("unexpected edit"); },
  };
  const changed = { ...base, updated_at: "2026-07-17T10:00:00Z" };
  for (const [before, now] of [
    [undefined, base], [base, undefined], [base, changed],
    [base, thesis("replacement", "active")], [base, thesis("active", "invalidated")],
  ]) {
    await assert.rejects(savePositionCase(writer, base.holding_id, before, now, {}), { status: 409 });
  }
});

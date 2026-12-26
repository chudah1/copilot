import test from "node:test";
import assert from "node:assert/strict";
import { signalCheck, staleCheck } from "../src/lib/check-receipt.ts";
import { coverageNote, pickFirstEvidence } from "../src/lib/first-evidence-check.ts";
import type { MonitoringEvent } from "../src/types/index.ts";

const pass = { triggered_by: "monitoring_run", finished_at: "2026-12-12T00:00:00Z",
  payload: { status: "complete" as const, selected_signal_ids: ["sales"], event_ids: ["new"] } };
const current = { id: "new", signal_id: "sales", thesis_id: "one", verdict: "supports", created_at: pass.finished_at } as MonitoringEvent;
const events: MonitoringEvent[] = [{ ...current, id: "old", verdict: "threatens" }, current];

test("a new selection, a stale receipt and a dismissed item cannot stand in for a current read", () => {
  assert.match(signalCheck(pass, "cash", events).label, /Not selected/);
  assert.equal(signalCheck(pass, "sales", events).event, current);
  const shared = { ...current, signal_id: "orders", matched_signal_ids: ["orders", "sales"] };
  assert.equal(signalCheck(pass, "sales", [shared]).event, shared);
  assert.equal(signalCheck(pass, "sales", [shared]).label, "Related evidence");
  assert.equal(pickFirstEvidence(events, "one", pass), current);
  assert.equal(signalCheck(pass, "sales", [{ ...current, review_action: "not_relevant" }]).event, undefined);
  assert.equal(signalCheck({ ...pass, payload: { status: "unavailable" } }, "sales", events).event, undefined);
  assert.equal(pickFirstEvidence(events, "one", { ...pass, payload: { event_ids: [] } }), null);
  assert.equal(staleCheck(pass.finished_at, Date.parse("2026-12-14T00:00:01Z")), true);
  assert.equal(staleCheck(pass.finished_at, Date.parse("2026-12-13T00:00:00Z")), false);
});

test("a recovered credit failure does not imply an unread item", () => {
  const classification = { fallback: 1, unavailable: 0, credits_exhausted: true, not_configured: false };
  const note = coverageNote({ ...pass, payload: { sources: {}, classification } });
  assert.match(note, /credits/);
  assert.match(note, /backup model/);
  assert.doesNotMatch(note, /couldn’t/);
});

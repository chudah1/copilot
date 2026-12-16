import assert from "node:assert/strict";
import test from "node:test";
import { firstEvidenceCheckStatus, pickFirstEvidence } from "../src/lib/first-evidence-check.ts";
import type { MonitoringEvent } from "../src/types/index.ts";

const pass = {
  triggered_by: "check_now",
  finished_at: "2026-12-16T12:00:00Z",
  payload: { sources: { edgar: { queried: true } } },
};

test("a quiet finished pass is distinct from waiting and failure", () => {
  assert.equal(firstEvidenceCheckStatus(null, false), "checking");
  assert.equal(firstEvidenceCheckStatus(null, true), "unavailable");
  assert.equal(firstEvidenceCheckStatus(pass, false), "complete");
  assert.equal(firstEvidenceCheckStatus({ ...pass, payload: { error: "Market data unavailable" } }, false), "unavailable");
});

test("a finished pass with a provider error reports partial coverage", () => {
  assert.equal(firstEvidenceCheckStatus({
    ...pass,
    payload: { sources: { ...pass.payload.sources, news: { queried: true, error: "Unavailable" } } },
  }, false), "partial");
});

test("the first finding comes from the saved reason and prioritizes a relevant source", () => {
  const finding = (id: string, overrides: Partial<MonitoringEvent> = {}) => ({
    id, thesis_id: "new", review_action: null, verdict: "supports",
    source_url: "https://example.com/filing", created_at: pass.finished_at, ...overrides,
  } as MonitoringEvent);

  const evidence = [
    finding("old", { thesis_id: "previous", verdict: "threatens" }),
    finding("dismissed", { review_action: "not_relevant", verdict: "threatens" }),
    finding("background", { verdict: "neutral" }),
    finding("support"),
    finding("challenge-without-source", { verdict: "threatens", source_url: "javascript:void(0)" }),
    finding("challenge", { verdict: "threatens" }),
  ];
  assert.equal(pickFirstEvidence(evidence, "new")?.id, "challenge");
  assert.equal(pickFirstEvidence(evidence, "missing"), null);
});

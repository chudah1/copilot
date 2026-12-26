import assert from "node:assert/strict";
import test from "node:test";
import { coachOutcomeCopy, decisionPromptCopy } from "../src/lib/dashboard-memory.ts";

const pattern = {
  kind: "attention", tone: "warning", instances: 4, hits: 2, headline: "", detail: "",
};

test("prompts require enough history for this exact decision", () => {
  assert.equal(decisionPromptCopy("add", [pattern]), null);
  assert.equal(decisionPromptCopy("close", []), null);
  assert.equal(decisionPromptCopy("dismiss", [{ ...pattern, instances: 2 }]), null);
  assert.equal(decisionPromptCopy("dismiss", [{ ...pattern, hits: 0 }]), null);
  assert.match(decisionPromptCopy("dismiss", [pattern])!, /2 of 4 past dismissals.*same assumption/);
  assert.match(decisionPromptCopy("close", [{ ...pattern, kind: "exit" }])!, /questioned a case.*2 of 4/);
  assert.match(decisionPromptCopy("add", [{ ...pattern, kind: "conviction" }])!, /stood by your reason.*2 of 4/);
});

test("follow-up counts include unknown outcomes and do not claim a prompt caused improvement", () => {
  const copy = coachOutcomeCopy({
    total_presented: 5, acted_count: 5, skipped_count: 0, last_feedback: "acted", last_mode: "mode",
    mode_stats: { mode: {
      presented_count: 5, acted_count: 5, skipped_count: 0, resolved_count: 5, helpful_count: 1, hurt_count: 2,
    } },
  });
  assert.match(copy!.body, /5 follow-ups.*1 matched.*2 went against.*For 2, there wasn’t enough/);
  assert.doesNotMatch(copy!.body, /usually|helped|worse|improved/);
});

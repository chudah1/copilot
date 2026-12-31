import assert from "node:assert/strict";
import test from "node:test";
import { currentDigestActions, digestResearch, digestStatusLabel } from "../src/lib/digest-status.ts";
import type { DashboardOpenLoop, Digest, Holding, Thesis } from "../src/types/index.ts";

const loop = {
  loop_key: "claim_review:first",
  loop_type: "claim_review",
  holding_id: "one",
  ticker: "NOW",
  title: "Renewals fell",
  age_days: 9,
  cta_href: "/dashboard/positions/NOW?tab=monitoring&event=first",
} as DashboardOpenLoop;

test("failed email delivery does not hide a readable digest", () => {
  assert.equal(digestStatusLabel({ status: "failed", content: { html: "<p>Update</p>" } } as Digest), "Saved in app");
  assert.equal(digestStatusLabel({ status: "failed", content: {} } as Digest), "Unavailable");
});

test("digest summaries distinguish ideas from distinct issuers, including legacy company-only reports", () => {
  assert.deepEqual(digestResearch({ idea_count: 1, company_count: 0, following_count: 2, following_updated_count: 1 }), {
    title: "Ideas you follow", summary: "1 idea · 2 companies · 1 with updates", settings: "/settings#idea-emails",
  });
  assert.deepEqual(digestResearch({ idea_count: 2, company_count: 1, following_count: 2, following_updated_count: 2 }), {
    title: "Ideas and companies you follow", summary: "2 ideas · 2 companies · 2 with updates", settings: "/settings#following-emails",
  });
  assert.deepEqual(digestResearch({ following_count: 1 }), {
    title: "Companies you follow", summary: "1 company", settings: "/settings#following-emails",
  });
  assert.equal(digestResearch({}), null);
});

test("a historical follow-up uses its live link and disappears on closure, snooze or replacement", () => {
  const digest = { content: { open_loops: [{ ...loop, cta_href: "/dashboard/positions/NOW" }] } } as Digest;
  const [current] = currentDigestActions(digest, { openLoops: [loop] });
  assert.equal(current.cta_href, loop.cta_href);
  assert.equal(current.carried_forward, true);
  assert.deepEqual(currentDigestActions(digest, { openLoops: [] }), []);
  assert.deepEqual(currentDigestActions(digest, { openLoops: [{ ...loop, loop_key: "claim_review:second" }] }), []);
});

test("only a matching live evidence event can revive a legacy raw review request", () => {
  const digest = { content: { action_queue: [
    { kind: "evidence", action_key: "old", cta_href: "/dashboard/positions/NOW?tab=monitoring&event=old" },
    { kind: "evidence", action_key: "new", cta_href: loop.cta_href },
  ] } } as Digest;
  const actions = currentDigestActions(digest, { openLoops: [loop] });
  assert.equal(actions.length, 1);
  assert.equal(actions[0].action_key, "follow_up:claim_review:first");
});

test("only a current holding with no reason or draft can receive a write prompt", () => {
  const digest = { content: { next_action: { kind: "write", action_key: "write:one", ticker: "NOW" } } } as Digest;
  const state = { openLoops: [], theses: [], holdings: [{ id: "one", ticker: "NOW_US_EQ" } as Holding] };
  assert.equal(currentDigestActions(digest, state)[0].cta_href, "/dashboard/positions/NOW_US_EQ?setup=1");
  assert.deepEqual(currentDigestActions(digest, { ...state, holdings: [] }), []);
  assert.deepEqual(currentDigestActions(digest, { ...state, theses: [{ holding_id: "one" } as Thesis] }), []);
  assert.deepEqual(currentDigestActions(digest, { ...state, openLoops: [loop] }), []);
});

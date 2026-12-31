import assert from "node:assert/strict";
import test from "node:test";
import { mutate } from "swr";
import { openLoopsKey, outstandingDecision } from "../src/lib/outstanding-decision.ts";

const decision = {
  loop_type: "claim_review", ticker: "NOW_US_EQ",
  title: "Subscription growth slowed for the second quarter.",
  cta_href: "/dashboard/positions/NOW_US_EQ?tab=monitoring&event=abc",
};

test("opens the first outstanding decision at the exact event the portfolio review points to", () => {
  const other = { ...decision, ticker: "TSLA", cta_href: "/dashboard/positions/TSLA?tab=monitoring&event=def" };
  assert.deepEqual(outstandingDecision([decision, other]), {
    title: "Review NOW", detail: decision.title, href: decision.cta_href,
  });
});

test("setup, quarterly calls, stale reasons and empty portfolios are not evidence decisions", () => {
  const other = ["draft_unreviewed", "quarterly_unsure", "review_overdue", "weak_thesis"]
    .map(loop_type => ({ ...decision, loop_type, ticker: "MSFT" }));
  assert.equal(outstandingDecision([]), null);
  assert.equal(outstandingDecision(other), null);
  assert.equal(outstandingDecision([...other, decision])?.href, decision.cta_href);
});

test("there is no request key for a guest and an old session or cleared review cannot resurface", async () => {
  assert.equal(openLoopsKey(null), null);
  await mutate(openLoopsKey(1), [decision], { revalidate: false });
  assert.deepEqual(await mutate(openLoopsKey(1)), [decision]);
  assert.equal(await mutate(openLoopsKey(2)), undefined);
  await mutate(openLoopsKey(1), undefined);
  assert.equal(await mutate(openLoopsKey(1)), undefined);
});

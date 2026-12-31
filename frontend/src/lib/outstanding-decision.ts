import type { DashboardOpenLoop } from "@/types";

type DecisionLoop = Pick<DashboardOpenLoop, "loop_type" | "ticker" | "title" | "cta_href">;

export function openLoopsKey(session: number | null) {
  return session === null ? null : ["/api/dashboard/open-loops", session] as const;
}

export function outstandingDecision(loops: readonly DecisionLoop[]) {
  // The server orders actionable reviews and already excludes snoozed items.
  const review = loops.find(loop => loop.loop_type === "claim_review");
  if (!review) return null;
  const ticker = review.ticker.replace(/(?:_US)?_EQ$/i, "");
  return { href: review.cta_href, title: `Review ${ticker}`, detail: review.title };
}

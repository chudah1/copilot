import type { Thesis, ThesisAssistResponse } from "@/types";
import { isCurrentThesis } from "./decision-state.ts";

type CaseText = Pick<Thesis, "why_own_it" | "must_remain_true" | "what_would_change_my_mind">;

// Summaries and watch hints only describe the wording they were generated for.
export function draftAssistance(
  text: CaseText,
  original: Thesis | null | undefined,
  assisted: ThesisAssistResponse | null,
): Pick<Thesis, "ai_summary" | "interpretation" | "source"> {
  const matches = (other: CaseText) => text.why_own_it === other.why_own_it &&
    (text.must_remain_true ?? "") === (other.must_remain_true ?? "") &&
    (text.what_would_change_my_mind ?? "") === (other.what_would_change_my_mind ?? "");
  const applicable = assisted && matches(assisted) ? assisted
    : original && isCurrentThesis(original) && matches(original) ? original : null;
  return {
    ai_summary: applicable?.ai_summary ?? null,
    interpretation: applicable?.interpretation ?? null,
    source: applicable?.source ?? "user",
  };
}

export function aiAssistWeakMessaging(
  investorProfile?: "thesis_driven" | "hearsay_driven" | null,
) {
  return {
    cardHeadline: "AI gave you a starting point.",
    cardDetail: "One manual pass will make it usable.",
    qualitySummary: "Good starting point. Give it one clean pass.",
    insightsLabel: "Needs your pass",
    insightsNextStep: "The draft is close. Make one clean pass on the driver and break condition.",
    insightsStatus: "AI drafted the frame, but it still needs your final judgment.",
    decisionTitle: "Finish the assisted draft before you add.",
    decisionBody:
      investorProfile === "hearsay_driven"
        ? "The AI gave you a starting point. Make the business reason and break condition fully yours before you add capital."
        : "The AI gave you a starting point. Make the driver and break condition fully yours before you add capital.",
    decisionCta: "Finish the draft →",
  };
}

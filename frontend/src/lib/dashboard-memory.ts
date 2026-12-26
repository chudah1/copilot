import type {
  DashboardCoachMemory,
  DashboardDecisionMemory,
  DashboardDecisionPattern,
} from "@/types";

export type DecisionMoment = "add" | "close" | "dismiss";

// Prompt only when the investor has enough comparable, completed follow-ups.
export function decisionPromptCopy(moment: DecisionMoment, patterns: DashboardDecisionPattern[] = []) {
  const kind = { add: "conviction", close: "exit", dismiss: "attention" }[moment];
  const pattern = patterns.find(item => item.kind === kind);
  if (!pattern || pattern.instances < 3 || pattern.hits < 0 || pattern.hits > pattern.instances) return null;
  const { hits, instances } = pattern;
  if (moment === "dismiss") {
    return hits === 0 ? null : `After ${hits} of ${instances} past dismissals, another serious warning appeared for the same assumption. Is this update unrelated, or does it change your view?`;
  }
  if (moment === "close") {
    return `After you questioned a case, at least one figure missed your limit in ${hits} of ${instances} follow-ups. Which assumption, if any, has changed?`;
  }
  return `After you stood by your reason, the figures met your limits in ${hits} of ${instances} follow-ups. What would you want to check next time?`;
}

export function patternKindCopy(kind: string | null | undefined) {
  switch (kind) {
    case "attention":
      return {
        chip: "Attention pattern",
        href: "/dashboard/quarterly-review?pattern=attention#decision-patterns",
      };
    case "conviction":
      return {
        chip: "Holding pattern",
        href: "/dashboard/quarterly-review?pattern=conviction#decision-patterns",
      };
    case "exit":
      return {
        chip: "Cases you questioned",
        href: "/dashboard/quarterly-review?pattern=exit#decision-patterns",
      };
    default:
      return {
        chip: "Learning",
        href: "/dashboard/quarterly-review#decision-patterns",
      };
  }
}

export function aggregateCoachOutcomes(coachMemory: DashboardCoachMemory | null | undefined) {
  if (!coachMemory) return null;
  return Object.values(coachMemory.mode_stats).reduce(
    (summary, stats) => {
      summary.resolved += stats.resolved_count;
      summary.helpful += stats.helpful_count;
      summary.hurt += stats.hurt_count;
      summary.acted += stats.acted_count;
      summary.skipped += stats.skipped_count;
      return summary;
    },
    { resolved: 0, helpful: 0, hurt: 0, acted: 0, skipped: 0 },
  );
}

export function coachOutcomeCopy(coachMemory: DashboardCoachMemory | null | undefined) {
  const summary = aggregateCoachOutcomes(coachMemory);
  if (!summary) return null;
  if (summary.resolved > 0) {
    const unknown = summary.resolved - summary.helpful - summary.hurt;
    return {
      body: `Of ${summary.resolved} follow-ups after a prompt, ${summary.helpful} matched your decision and ${summary.hurt} went against it.` +
        (unknown > 0 ? ` For ${unknown}, there wasn’t enough to compare.` : ""),
      summary,
    };
  }
  if (summary.acted > 0) {
    return {
      body: `You acted on ${summary.acted} prompt${summary.acted === 1 ? "" : "s"}. No follow-up is available yet.`,
      summary,
    };
  }
  return null;
}

export function decisionMemoryCta(memory: DashboardDecisionMemory) {
  if (memory.has_pattern) return "Review this pattern";
  if (memory.resolved_count > 0) return "See recent decisions";
  return "Open quarterly review";
}

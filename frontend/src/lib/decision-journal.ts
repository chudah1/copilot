export interface Condition {
  metric: string;
  operator: string;
  threshold: number;
  value_now: number;
  held: boolean;
}

export interface PriorClaimDecision {
  decided_at: string;
  verdict: string;
  action: string | null;
  resolved_at: string | null;
  conditions: Condition[];
  later_warning: boolean | null;
}

export function priorClaimTitle(prior: PriorClaimDecision) {
  if (prior.verdict === "holds") return "You stood by this assumption.";
  if (prior.verdict === "weakened") return "You were less sure about this assumption.";
  if (prior.verdict === "broken") {
    if (prior.action === "rewrite") return "You chose to rewrite your reason.";
    if (prior.action === "keep_lowered") return "You lowered your confidence in the case.";
    return "You said this assumption no longer held.";
  }
  if (["ignored", "not_relevant"].includes(prior.verdict)) return "You dismissed an update about this assumption.";
  return (decisions[prior.verdict] ?? "You reviewed this assumption") + ".";
}

export function priorClaimOutcome(prior: PriorClaimDecision) {
  if (!prior.resolved_at) return "The follow-up is still pending.";
  if (prior.later_warning === true) return "Another serious warning appeared for this assumption.";
  if (prior.later_warning === false) return "No further serious warning was recorded by this check.";
  return prior.conditions.map(conditionText).filter(Boolean).join(" ") || "No comparable figure was available for this assumption.";
}

export interface JournalEntry {
  id: string;
  ticker: string;
  name: string;
  source: "event_review" | "quarterly_review" | "thesis_check_in";
  verdict: string;
  action: string | null;
  decided_at: string;
  reason: string | null;
  note: string | null;
  context: string;
  answers: { label: string; status: "holds" | "weakened" | "broken"; note: string | null }[];
  checked_at: string | null;
  follow_up_at: string | null;
  check_due: boolean;
  conditions: Condition[];
  evidence: { recorded_at: string; fact: string; source_url: string | null }[];
}

export interface JournalPage {
  entries: JournalEntry[];
  tickers: string[];
  next_cursor: string | null;
}

const decisions: Record<string, string> = {
  reaffirmed: "You stood by your reason",
  lowered_confidence: "You lowered your confidence",
  invalidated: "You ruled out your reason",
  not_relevant: "You marked this as not relevant",
  ignored: "You dismissed this update",
  yes_absolutely: "You’d buy again",
  probably: "You’d probably buy again",
  not_sure: "You weren’t sure you’d buy again",
  no: "You wouldn’t buy again",
};

export function decisionTitle(entry: Pick<JournalEntry, "source" | "verdict" | "action" | "answers">) {
  if (entry.source !== "thesis_check_in") return decisions[entry.verdict] ?? "You reviewed your reason";
  if (entry.action === "invalidate" || entry.verdict === "exited") return "You ruled out your reason";
  if (entry.action === "reaffirm") return "You stood by your reason";
  if (entry.action === "rewrite") return "You chose to rewrite your reason";
  if (entry.action === "keep_lowered") return "You lowered your confidence";
  if (entry.answers.some(a => a.status === "broken")) return "Part of your reason no longer held";
  if (entry.answers.some(a => a.status === "weakened")) return "Your reason looked weaker";
  if (entry.answers.length === 1) return "You stood by this assumption";
  return entry.answers.length ? "You stood by these assumptions" : "You reviewed your reason";
}

const metrics: Record<string, string> = {
  revenue_growth_yoy: "Year-on-year revenue growth",
  earnings_growth_yoy: "Year-on-year earnings growth",
  dividend_yield: "Dividend yield",
  pe_ratio: "Price-to-earnings ratio",
};
const operators: Record<string, string> = { ">=": "at least", "<=": "at most", ">": "above", "<": "below", "==": "exactly" };

export function conditionText(condition: Condition) {
  const { metric, operator, threshold, value_now } = condition;
  if (!metrics[metric] || !operators[operator] || !Number.isFinite(threshold) || !Number.isFinite(value_now)) return null;
  const format = new Intl.NumberFormat("en-GB", {
    style: metric === "pe_ratio" ? "decimal" : "percent",
    maximumSignificantDigits: 8,
  }).format;
  return `${metrics[metric]} was ${format(value_now)}. Your threshold was ${operators[operator]} ${format(threshold)}.`;
}

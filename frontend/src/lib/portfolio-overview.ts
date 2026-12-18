import type { Holding, HoldingPulse, LivePrice } from "@/types";

// A thesis can remain in "needs_review" while its owner rewrites it,
// even after all the evidence decisions have been recorded.
export function pendingRewrite(item?: HoldingPulse) {
  return item?.pulse_basis === "evidence" && item.pulse_status === "review"
    && item.unresolved_event_count === 0;
}

export function evidenceQueue(pulses: HoldingPulse[]) {
  return pulses
    .filter(item => item.has_thesis && !pendingRewrite(item) && item.pulse_basis === "evidence" && item.pulse_status !== "intact")
    .sort((a, b) => Number(b.pulse_status === "review") - Number(a.pulse_status === "review")
      || b.urgency_score - a.urgency_score);
}

export function allocationByValue(holdings: Holding[], prices: Record<string, LivePrice>, total: number) {
  if (holdings.length < 2 || !(total > 0)) return [];
  const ranked = holdings.map(holding => ({
    holding,
    value: prices[holding.ticker]?.current_value ?? holding.current_value,
  }));
  // A partial or mixed snapshot would make the bar imply coverage we don't have.
  if (ranked.some(({ value }) => value == null || !Number.isFinite(value) || value < 0)) return [];
  const sorted = ranked
    .map(({ holding, value }) => ({ holding, weight: (value ?? 0) / total }))
    .filter(item => item.weight > 0)
    .sort((a, b) => b.weight - a.weight);
  const sum = sorted.reduce((n, item) => n + item.weight, 0);
  if (sorted.length < 2 || Math.abs(sum - 1) > 0.001) return [];

  const segments: { holding: Holding | null; weight: number }[] = sorted.slice(0, 4);
  if (sorted.length > 4) {
    segments[3] = { holding: null, weight: sorted.slice(3).reduce((n, item) => n + item.weight, 0) };
  }
  return segments;
}

export function weightLabel(percent: number) {
  if (percent > 0 && percent < 0.1) return "<0.1%";
  if (percent > 99.9 && percent < 100) return ">99.9%";
  return percent.toFixed(1) + "%";
}

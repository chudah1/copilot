import type { EvidenceCheckPass } from "./first-evidence-check";
import type { MonitoringEvent } from "../types/index";

const staleAfter = 48 * 60 * 60 * 1000;

export function staleCheck(finishedAt?: string | null, now = Date.now()) {
  return Boolean(finishedAt && now - Date.parse(finishedAt) > staleAfter);
}

export function signalCheck(pass: EvidenceCheckPass | null, id: string, events: MonitoringEvent[]) {
  if (!pass?.finished_at) return { label: "No check recorded yet." };
  const { selected_signal_ids: selected, event_ids: ids, status, error } = pass.payload;
  if (selected && !selected.includes(id)) return { label: "Not selected for the last check." };
  if (status === "unavailable" || error) return { label: "Last check unavailable." };
  if (!selected) return { label: "No check history for this signal yet." };
  const event = events.filter(item => (item.signal_id === id || item.matched_signal_ids?.includes(id)) && ids?.includes(item.id) &&
    item.review_action !== "not_relevant" && item.review_action !== "ignored")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
  // A shared source is useful context, but its verdict belongs to the primary check.
  const verdict = event?.signal_id === id ? event.verdict : null;
  const label = verdict === "supports" ? "Supports your reason"
    : verdict === "threatens" ? "Challenges your reason"
    : verdict === "review" ? "Worth reviewing"
    : event ? "Related evidence" : status === "partial" ? "Check incomplete"
    : "Included in the check";
  return { label, date: pass.finished_at, event };
}

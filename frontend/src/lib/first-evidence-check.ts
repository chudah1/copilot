import type { CheckNowResponse, CoverageStatus, HoldingPulse, MonitoringEvent } from "../types/index";

export interface EvidenceCheckPass {
  triggered_by: string;
  finished_at: string | null;
  payload: {
    status?: CoverageStatus;
    error?: string;
    sources?: Record<string, {
      queried?: boolean;
      error?: string;
      details?: { error_quarters?: Record<string, unknown> };
    }>;
  };
}

export function latestEvidenceCheck(passes: EvidenceCheckPass[]) {
  return passes.find((pass) =>
    pass.finished_at && (pass.triggered_by === "check_now" || pass.triggered_by === "monitoring_run")
  ) ?? null;
}

export function manualCheckResult(
  pulse: Pick<HoldingPulse, "last_check_now_at" | "last_check_now_status" | "last_check_now_events"> | undefined,
  since: number,
): CheckNowResponse | null {
  // A scheduled check can finish while the user's request is still in flight.
  if (!pulse?.last_check_now_at || !pulse.last_check_now_status) return null;
  if (!(Date.parse(pulse.last_check_now_at) >= since)) return null;
  return {
    status: pulse.last_check_now_status === "complete" ? "completed" : pulse.last_check_now_status,
    events_created: pulse.last_check_now_events ?? 0,
    next_available_at: null,
    snapshot: null,
  };
}

export function firstEvidenceCheckStatus(pass: EvidenceCheckPass | null, stoppedWaiting: boolean) {
  if (!pass?.finished_at) return stoppedWaiting ? "unavailable" : "checking";
  if (pass.payload.error) return "unavailable";
  if (pass.payload.status) return pass.payload.status;
  const sources = Object.values(pass.payload.sources ?? {});
  if (!sources.some((source) => source.queried && !source.error)) return "unavailable";
  return sources.some((source) => source.error || Object.keys(source.details?.error_quarters ?? {}).length > 0)
    ? "partial"
    : "complete";
}

export function evidenceSourceUrl(source: string | null) {
  if (!source) return null;
  try {
    const url = new URL(source);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

export function pickFirstEvidence(events: MonitoringEvent[], thesisId: string) {
  const findings = events.filter((event) =>
    event.thesis_id === thesisId &&
    event.review_action !== "not_relevant" &&
    (event.verdict === "supports" || event.verdict === "threatens" || event.verdict === "review")
  );
  const priority = (event: MonitoringEvent) =>
    event.verdict === "threatens" ? 0 : event.verdict === "review" ? 1 : 2;
  return findings.sort((a, b) =>
    priority(a) - priority(b) ||
    Number(Boolean(evidenceSourceUrl(b.source_url))) - Number(Boolean(evidenceSourceUrl(a.source_url))) ||
    Date.parse(b.created_at) - Date.parse(a.created_at)
  )[0] ?? null;
}

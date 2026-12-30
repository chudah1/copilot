import type { CheckNowResponse, CoverageStatus, HoldingPulse, MonitoringEvent } from "../types/index";

interface DirectObservation {
  status: "checked" | "unavailable" | "unsupported";
  series_id?: string;
  label?: string;
  as_of?: string;
  value?: number;
  unit?: string;
}

interface EvidenceSource {
  queried?: boolean;
  error?: string;
  details?: {
    status?: string;
    include_company?: boolean;
    failed_queries?: string[];
    error_quarters?: Record<string, unknown>;
    unusable_quarters?: Record<string, unknown>;
    returned_quarters?: string[];
    empty_quarters?: string[];
    unsupported?: boolean;
    missing?: string[];
    limit_reached?: boolean;
    signals?: Record<string, DirectObservation>;
  };
}

export interface EvidenceCheckPass {
  thesis_id?: string;
  started_at?: string;
  triggered_by: string;
  finished_at: string | null;
  payload: {
    status?: CoverageStatus;
    selected_signal_ids?: string[];
    event_ids?: string[];
    classification?: {
      unavailable: number;
      fallback: number;
      credits_exhausted: boolean;
      not_configured: boolean;
    };
    error?: string;
    sources?: Record<string, EvidenceSource>;
  };
}

const liveEvidenceTriggers = new Set(["check_now", "monitoring_run", "first_pulse", "post_earnings"]);

export function latestEvidenceCheck(passes: EvidenceCheckPass[], thesisId?: string, caseChangedAt?: string) {
  return passes.find((pass) =>
    pass.finished_at && liveEvidenceTriggers.has(pass.triggered_by) &&
    (!thesisId || !pass.thesis_id || pass.thesis_id === thesisId) &&
    (!caseChangedAt || Date.parse(pass.started_at ?? pass.finished_at) >= Date.parse(caseChangedAt))
  ) ?? null;
}

export function manualCheckResult(
  pulse: Pick<HoldingPulse, "last_check_now_at" | "last_check_now_status" | "last_check_now_events"> | undefined,
  since: number,
): CheckNowResponse | null {
  // Automatic checks can finish while the user's manual request is in flight.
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
  const statuses = Object.values(pass.payload.sources ?? {}).filter((source) => source.queried).map(sourceStatus);
  if (!statuses.some((status) => status !== "unavailable")) return "unavailable";
  return statuses.every((status) => status === "complete") ? "complete" : "partial";
}

export function sourceStatus(source: EvidenceSource): CoverageStatus {
  if (source.details?.status === "partial") return "partial";
  if (source.error || source.details?.status === "unavailable") return "unavailable";
  if (Object.keys(source.details?.error_quarters ?? {}).length ||
    Object.keys(source.details?.unusable_quarters ?? {}).length) {
    return source.details?.returned_quarters?.length || source.details?.empty_quarters?.length ? "partial" : "unavailable";
  }
  return "complete";
}

export function isDirectSignal(type: string, entity: string | null) {
  return type === "macro_series_change" ||
    (type === "price_move" && (entity === "commodity" || entity === "macro_series" || entity === "benchmark"));
}

// A selected signal is a preference, not proof that its source returned data.
export function directReading(pass: EvidenceCheckPass | null, signalId: string) {
  const observation = pass?.payload.sources?.macro_data?.details?.signals?.[signalId];
  if (observation?.status === "unsupported") return "No direct data source for this check.";
  if (pass?.payload.error || observation?.status === "unavailable") return "No reading available in the last check.";
  if (observation?.status !== "checked" || typeof observation.value !== "number" || !Number.isFinite(observation.value)
    || !observation.as_of || !Number.isFinite(Date.parse(observation.as_of))) return "No reading recorded yet.";
  const monthly = observation.series_id === "PCEPILFE";
  const date = new Date(observation.as_of).toLocaleDateString("en-GB", {
    timeZone: "UTC", day: monthly ? undefined : "numeric", month: "short", year: "numeric",
  });
  const value = observation.value.toFixed(2);
  const amount = observation.unit === "USD/barrel" ? `$${value} per barrel` : `${value}${observation.unit ?? ""}`;
  return `${amount}${monthly ? " YoY" : ""} · ${date}`;
}

// Never surface provider errors: older receipts can include raw billing diagnostics.
export function coverageNote(pass: EvidenceCheckPass | null) {
  const sources = pass?.payload.sources;
  if (!sources || pass?.payload.error) return "";
  const { gemini_news: primary, fallback_news: backup, macro_data: macro } = sources;
  const notes: string[] = [];
  const review = pass?.payload.classification;
  if (review?.credits_exhausted) notes.push("An AI provider ran out of credits.");
  if (review?.fallback) notes.push("A backup model reviewed some evidence.");
  if (review?.unavailable) {
    notes.push(review.not_configured ? "AI review isn’t set up." : "Some evidence couldn’t be assessed.");
  }
  const market = sources.qualitative_market_data;
  if (market?.queried && market.details?.missing?.includes("alpha_vantage")) {
    notes.push("We used a backup source for market data.");
  }
  if (primary?.details?.limit_reached) notes.push("The news search reached its usage limit.");
  if (primary && (sourceStatus(primary) === "unavailable" || primary.details?.status === "not_configured")) {
    if (!backup?.queried || !backup.details?.include_company ||
      backup.details.failed_queries?.includes("company") || sourceStatus(backup) === "unavailable") {
      notes.push("We couldn’t check company news.");
    } else if (sourceStatus(backup) === "partial") {
      notes.push("We could only check some news sources.");
    } else {
      notes.push("We used a backup news source.");
    }
  } else if ((primary && sourceStatus(primary) === "partial") || (backup?.queried && sourceStatus(backup) !== "complete")) {
    notes.push("We could only check some news sources.");
  }
  if (macro && sourceStatus(macro) !== "complete") {
    const missed = Object.values(macro.details?.signals ?? {}).filter((item) => item.status !== "checked");
    const labels = new Set(missed.map((item) => item.label));
    const [label] = labels;
    notes.push(labels.size === 1 && label
      ? `No reading available for ${label}.`
      : "Some direct readings were unavailable.");
  }
  return notes.join(" ");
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

export function pickFirstEvidence(events: MonitoringEvent[], thesisId: string, pass?: EvidenceCheckPass | null) {
  const findings = events.filter((event) =>
    event.thesis_id === thesisId &&
    (!pass?.payload.event_ids || pass.payload.event_ids.includes(event.id)) &&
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

import type {
  ConvictionLogResponse,
  DashboardOpenLoop,
  Holding,
  HoldingPulse,
  MonitoringEvent,
  MonitoringGap,
  OnboardingState,
  PortfolioPulse,
  ReviewedItem,
  SupportingItem,
  Thesis,
  ThesisDecompositionEnvelope,
  UpcomingEarnings,
} from "@/types";
import { ApiError } from "./errors.ts";
import { isCurrentThesis } from "./decision-state.ts";

export interface PositionWorkspaceReader {
  get<T>(path: string): Promise<T>;
}

export interface PositionWorkspaceSnapshot {
  holdings: Holding[];
  holding: Holding | null;
  theses: Thesis[];
  activeThesis: Thesis | undefined;
  openLoops: DashboardOpenLoop[];
  events: MonitoringEvent[];
  convictionLog: ConvictionLogResponse | null;
  upcomingEarnings: UpcomingEarnings | null;
  onboardingState: OnboardingState | null;
  monitoringGaps: MonitoringGap[];
  pulse: HoldingPulse | null;
  reviewedItems: ReviewedItem[];
  supportingItems: SupportingItem[];
  decompositionEnvelope: ThesisDecompositionEnvelope | null;
}

export async function loadPositionWorkspace(
  reader: PositionWorkspaceReader,
  ticker: string,
  options?: { optionalTimeoutMs?: number },
): Promise<PositionWorkspaceSnapshot> {
  const optionalTimeoutMs = options?.optionalTimeoutMs ?? 2_000;
  const holdings = await reader.get<Holding[]>("/api/portfolio/holdings");
  const holding = holdings.find((item) => item.ticker === ticker) ?? null;
  if (!holding) return emptySnapshot(holdings);

  const [
    theses,
    openLoops,
    events,
    convictionLog,
    earnings,
    onboardingState,
    monitoringGaps,
    portfolioPulse,
    reviewedItems,
    supportingItems,
  ] = await Promise.all([
    reader.get<Thesis[]>(`/api/theses/holding/${holding.id}`),
    optional(reader.get<DashboardOpenLoop[]>(`/api/dashboard/open-loops?holding_id=${holding.id}`), [], optionalTimeoutMs),
    reader.get<MonitoringEvent[]>(`/api/monitoring/holdings/${holding.id}/events`),
    optional(reader.get<ConvictionLogResponse>(`/api/portfolio/holdings/${holding.id}/conviction-log`), null, optionalTimeoutMs),
    optional(reader.get<UpcomingEarnings[]>("/api/portfolio/upcoming-earnings"), [], optionalTimeoutMs),
    optional(reader.get<OnboardingState>("/api/onboarding/state"), null, optionalTimeoutMs),
    optional(reader.get<MonitoringGap[]>("/api/monitoring/gaps"), [], optionalTimeoutMs),
    optional(reader.get<PortfolioPulse>("/api/portfolio/pulse"), null, optionalTimeoutMs),
    optional(reader.get<ReviewedItem[]>(`/api/monitoring/holdings/${holding.id}/reviewed`), [], optionalTimeoutMs),
    optional(reader.get<SupportingItem[]>(`/api/monitoring/holdings/${holding.id}/supporting`), [], optionalTimeoutMs),
  ]);
  const activeThesis = selectActiveThesis(theses);
  const decompositionEnvelope = activeThesis
    ? await loadDecomposition(reader, activeThesis.id, optionalTimeoutMs)
    : null;

  return {
    holdings,
    holding,
    theses,
    activeThesis,
    openLoops,
    events: currentCaseEvents(events, activeThesis),
    convictionLog,
    upcomingEarnings: earnings.find((item) => item.holding_id === holding.id) ?? null,
    onboardingState,
    monitoringGaps,
    pulse: portfolioPulse?.pulses.find((item) => item.holding_id === holding.id) ?? null,
    reviewedItems,
    supportingItems,
    decompositionEnvelope,
  };
}

export function selectActiveThesis(theses: Thesis[]) {
  return theses.find(isCurrentThesis);
}

export function currentCaseEvents(events: MonitoringEvent[], thesis: Thesis | undefined) {
  if (!isCurrentThesis(thesis)) return [];
  const since = Date.parse(thesis.case_changed_at ?? thesis.created_at);
  return events.filter(event => event.thesis_id === thesis.id && Date.parse(event.created_at) >= since);
}

export const caseConflictMessage =
  "This position’s reason changed while you were editing. Your changes weren’t saved. Copy your draft, then reload to review the latest version.";

// A refresh may change the current case while the editor is open. Never rebase
// unsaved text onto that new row or version, even after a rejected create.
export async function savePositionCase(
  writer: {
    post<T>(path: string, body: unknown): Promise<T>;
    put<T>(path: string, body: unknown): Promise<T>;
  },
  holdingId: string,
  base: Thesis | undefined,
  current: Thesis | undefined,
  data: Partial<Thesis>,
) {
  if (base?.id !== current?.id || base?.updated_at !== current?.updated_at ||
      (base && (base.holding_id !== holdingId || !isCurrentThesis(base) || !isCurrentThesis(current)))) {
    throw new ApiError(409, caseConflictMessage);
  }
  return base
    ? writer.put<Thesis>(`/api/theses/${base.id}`, {
        ...data,
        ...(base.updated_at ? { expected_updated_at: base.updated_at } : {}),
      })
    : writer.post<Thesis>("/api/theses", { ...data, holding_id: holdingId });
}

export function selectLatestInvalidatedThesis(theses: Thesis[]) {
  return [...theses]
    .filter((thesis) => thesis.status === "invalidated")
    .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())[0];
}

async function loadDecomposition(
  reader: PositionWorkspaceReader,
  thesisId: string,
  timeoutMs: number,
) {
  try {
    return await withDeadline(
      reader.get<ThesisDecompositionEnvelope>(`/api/theses/${thesisId}/decomposition`),
      timeoutMs,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "Failed to load decomposition";
    return message.includes("Decomposition not found")
      ? null
      : { status: "failed", message, decomposition: null } satisfies ThesisDecompositionEnvelope;
  }
}

async function optional<T>(request: Promise<T>, fallback: T, timeoutMs: number): Promise<T> {
  try {
    return await withDeadline(request, timeoutMs);
  } catch {
    return fallback;
  }
}

async function withDeadline<T>(request: Promise<T>, timeoutMs: number): Promise<T> {
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => reject(new Error("Workspace request timed out")), timeoutMs);
  });
  try {
    return await Promise.race([request, deadline]);
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}

function emptySnapshot(holdings: Holding[]): PositionWorkspaceSnapshot {
  return {
    holdings,
    holding: null,
    theses: [],
    activeThesis: undefined,
    openLoops: [],
    events: [],
    convictionLog: null,
    upcomingEarnings: null,
    onboardingState: null,
    monitoringGaps: [],
    pulse: null,
    reviewedItems: [],
    supportingItems: [],
    decompositionEnvelope: null,
  };
}

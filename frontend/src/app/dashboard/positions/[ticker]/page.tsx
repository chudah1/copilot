"use client";

import { Suspense, startTransition, useEffect, useMemo, useRef, useState } from "react";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { motion, AnimatePresence } from "framer-motion";
import useSWR, { useSWRConfig } from "swr";
import { api } from "@/lib/api";
import { useInvalidateDashboardOverview } from "@/lib/dashboard-overview";
import { afterFirstReview } from "@/lib/onboarding-wizard";
import { ApiError, getErrorMessage } from "@/lib/errors";
import { latestEvidenceCheck, pickFirstEvidence, type EvidenceCheckPass } from "@/lib/first-evidence-check";
import { getCaseReviewPressure, pulseForCase } from "@/lib/decision-state";
import {
  clearPreActionCheckpointDraft,
  loadPreActionCheckpointDraft,
  type PreActionCheckpointDraft,
} from "@/lib/pre-action-checkpoint";
import {
  caseConflictMessage,
  currentCaseEvents,
  loadPositionWorkspace,
  savePositionCase,
  selectActiveThesis,
  selectLatestInvalidatedThesis,
} from "@/lib/position-workspace";
import { formatDate } from "@/lib/utils";
import { toast } from "sonner";
import { ThesisCard } from "@/components/thesis/thesis-card";
import { ConvictionLog } from "@/components/thesis/conviction-log";
import { ResearchQuestions } from "@/components/research/research-questions";
import { loggedQuestions } from "@/lib/research-intent";
import { ThesisDecompositionReview } from "@/components/thesis/thesis-decomposition-review";
import { HistoricalAuditCard } from "@/components/thesis/historical-audit-card";
import { FirstEvidenceCheck } from "@/components/thesis/first-evidence-check";
import { ThesisEditor } from "@/components/thesis/thesis-editor";
import { GuidedThesisSetup } from "@/components/thesis/guided-thesis-setup";
import { InvalidateDialog } from "./invalidate-dialog";
import { MonitoringTab } from "./monitoring-tab";
import { PositionHeader } from "./position-header";
import type { PositionSectionId } from "./position-header";
import { PositionNoteDialog } from "./position-note-dialog";
import { ThesisHealthCheck } from "@/components/thesis/thesis-health-check";
import { CounterThesisCard } from "@/components/thesis/counter-thesis-card";
import { OpenLoopsSection } from "@/components/dashboard/open-loops-section";
import { InfoTip } from "@/components/ui/info-tip";
import { EarningsReviewModal } from "@/components/thesis/earnings-review-modal";
import type {
  CheckNowResponse,
  ConfirmDecompositionRequest,
  ConvictionLogResponse,
  DashboardOpenLoop,
  HealthCheckResult,
  HistoricalAuditResponse,
  Holding,
  HoldingPulse,
  MonitoringEvent,
  MonitoringGap,
  OnboardingState,
  PortfolioPulse,
  ReviewedItem,
  SubmitClaimReviewsResponse,
  SupportingItem,
  Thesis,
  ThesisAssistResponse,
  ThesisDecompositionEnvelope,
  UpcomingEarnings,
} from "@/types";


import type {
  TabId,
  ThesisSubTab,
  NextStepNotice,
} from "./position-helpers";
import {
  cleanTicker,
  getThesisInsights,
  positionCopy,
  getDecisionPrompt,
  getThesisHandoffPrompt,
  getBlindSpotArrivalCopy,
  describeWatchHint,
  getMonitoringPreviewItems,
  buildPostSaveNotice,
  buildPostDecompositionNotice,
  buildPostConfirmationNotice,
  buildPostInvalidationNotice,
  buildCheckNowNotice,
  isRecentEvent,
} from "./position-helpers";
import { encodePositionTab, resolvePositionTabs } from "./position-tab-state";

function PositionDetailInner() {
  const { ticker } = useParams<{ ticker: string }>();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const { mutate: mutateSWR } = useSWRConfig();
  const invalidateOverview = useInvalidateDashboardOverview();
  const requestedTab = searchParams.get("tab");
  const initialRequestedTab = useRef(requestedTab);
  const editRequested = searchParams.get("edit") === "1";
  const guidedSetupRequested = searchParams.get("setup") === "1";
  const initialTabState = resolvePositionTabs(requestedTab);
  const [activeTab, setActiveTab] = useState<TabId>(
    initialTabState.activeTab,
  );
  const [thesisSubTab, setThesisSubTab] = useState<ThesisSubTab>(
    initialTabState.thesisSubTab,
  );
  const [holdings, setHoldings] = useState<Holding[]>([]);
  const [theses, setTheses] = useState<Thesis[]>([]);
  const [openLoops, setOpenLoops] = useState<DashboardOpenLoop[]>([]);
  const [holdingEvents, setEvents] = useState<MonitoringEvent[]>([]);
  const [loadedEnvelope, setDecompositionEnvelope] = useState<ThesisDecompositionEnvelope | null>(null);
  const [editSession, setEditSession] = useState<{ base?: Thesis; conflict?: boolean } | null>(null);
  const editing = editSession !== null;
  const [invalidateOpen, setInvalidateOpen] = useState(false);
  const [invalidateReason, setInvalidateReason] = useState("");
  const [reaffirming, setReaffirming] = useState(false);
  const [decompositionLoading, setDecompositionLoading] = useState(false);
  const [decompositionSaving, setDecompositionSaving] = useState(false);
  const [convictionLog, setConvictionLog] = useState<ConvictionLogResponse | null>(null);
  const [convictionLogLoading, setConvictionLogLoading] = useState(false);
  const [noteSaving, setNoteSaving] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const [upcomingEarnings, setUpcomingEarnings] = useState<UpcomingEarnings | null>(null);
  const [holdingPulse, setPulse] = useState<HoldingPulse | null>(null);
  const [reviewedItems, setReviewedItems] = useState<ReviewedItem[]>([]);
  const [supportingItems, setSupportingItems] = useState<SupportingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [healthCheck, setHealthCheck] = useState<HealthCheckResult | null>(null);
  const [healthCheckLoading, setHealthCheckLoading] = useState(false);
  const [showCounterThesis, setShowCounterThesis] = useState(false);
  const [showAnalysis, setShowAnalysis] = useState(false);
  const [showEarningsReview, setShowEarningsReview] = useState(false);
  const [onboardingState, setOnboardingState] = useState<OnboardingState | null>(null);
  const [nextStepNotice, setNextStepNotice] = useState<NextStepNotice | null>(null);
  const [hasPromptedBlindSpotEditor, setHasPromptedBlindSpotEditor] = useState(false);
  const [deleteConfirming, setDeleteConfirming] = useState(false);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const [allGaps, setAllGaps] = useState<MonitoringGap[]>([]);
  const [historicalAudit, setHistoricalAudit] = useState<HistoricalAuditResponse | null>(null);
  const [historicalAuditThesisId, setHistoricalAuditThesisId] = useState<string | null>(null);
  const [firstCheck, setFirstCheck] = useState<{
    thesisId: string;
    caseChangedAt: string | undefined;
    pass: EvidenceCheckPass | null;
    stoppedWaiting: boolean;
  } | null>(null);
  const [firstCheckRefresh, setFirstCheckRefresh] = useState(0);
  const [guidedSetupActive, setGuidedSetupActive] = useState(false);
  const [guidedPreviousMapId, setGuidedPreviousMapId] = useState<string | null>(null);
  const [guidedReuseExistingMap, setGuidedReuseExistingMap] = useState(false);

  const holding = holdings.find((h) => h.ticker === ticker);
  const activeThesis = selectActiveThesis(theses);
  const caseChangedAt = activeThesis?.case_changed_at ?? activeThesis?.created_at;
  const pulse = holdingPulse ? pulseForCase(holdingPulse, activeThesis) ?? null : null;
  const events = currentCaseEvents(holdingEvents, activeThesis);
  const signalMap = loadedEnvelope?.decomposition;
  const decompositionEnvelope = signalMap && (signalMap.thesis_id !== activeThesis?.id ||
    (caseChangedAt && Date.parse(signalMap.created_at) < Date.parse(caseChangedAt))) ? null : loadedEnvelope;
  const currentHistoricalAudit =
    historicalAuditThesisId === activeThesis?.id ? historicalAudit : null;
  const fromOnboarding = searchParams.get("source") === "onboarding";
  const firstCheckThesisId = fromOnboarding && searchParams.get("first_check") === activeThesis?.id
    ? activeThesis?.id
    : undefined;
  const firstCheckHoldingId = firstCheckThesisId ? holding?.id : undefined;
  const currentFirstCheck = firstCheck?.thesisId === firstCheckThesisId && firstCheck?.caseChangedAt === caseChangedAt ? firstCheck : null;
  // The first-check flow already polls this receipt. Otherwise fetch it only on
  // tabs that show source details and refresh it when Check now finishes.
  const showCoverage = activeTab === "monitoring" || thesisSubTab === "signals";
  const { data: passes, error: coverageError, isLoading: loadingCoverage } = useSWR<EvidenceCheckPass[]>(
    activeThesis && !editing && showCoverage && !firstCheckThesisId
      ? [`/api/monitoring/theses/${activeThesis.id}/coverage/passes?live_only=true&limit=1`,
        caseChangedAt, pulse?.last_checked_at, pulse?.last_check_now_at]
      : null,
    ([path]: [string, ...unknown[]]) => api.get<EvidenceCheckPass[]>(path),
    { shouldRetryOnError: false },
  );
  const latestPass = firstCheckThesisId
    ? currentFirstCheck?.pass ?? null
    : coverageError ? null : latestEvidenceCheck(passes ?? [], activeThesis?.id, caseChangedAt);
  const fromBlindSpot = searchParams.get("source") === "dashboard_blind_spot";
  const fromSimulateCheckpoint = searchParams.get("source") === "simulate_checkpoint";
  const arrivedOnDecisionTrail = requestedTab === "decisions";
  const latestInvalidatedThesis = selectLatestInvalidatedThesis(theses);
  const checkpointDraft: PreActionCheckpointDraft | null = useMemo(
    () => (fromSimulateCheckpoint ? loadPreActionCheckpointDraft(ticker) : null),
    [fromSimulateCheckpoint, ticker],
  );

  const beginEditing = (forceGuided = false, base = activeThesis) => {
    if (editing) return;
    setGuidedPreviousMapId(null);
    setGuidedReuseExistingMap(false);
    setGuidedSetupActive(
      forceGuided || !base || base.status === "draft",
    );
    setEditSession({ base });
  };

  const refreshPulse = async (holdingId: string) => {
    const portfolioPulse = await api.get<PortfolioPulse>("/api/portfolio/pulse").catch(() => null);
    const updated = portfolioPulse?.pulses.find((p) => p.holding_id === holdingId) ?? null;
    setPulse(updated);
    if (portfolioPulse) {
      await mutateSWR("/api/portfolio/pulse", portfolioPulse, { revalidate: false });
    }
    return portfolioPulse;
  };

  const syncRouteTab = (nextActiveTab: TabId, nextThesisSubTab: ThesisSubTab) => {
    const nextTab = encodePositionTab(nextActiveTab, nextThesisSubTab);
    const params = new URLSearchParams(searchParams.toString());
    if (nextTab) {
      params.set("tab", nextTab);
    } else {
      params.delete("tab");
    }
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  };

  const openThesisSubTab = (nextThesisSubTab: ThesisSubTab) => {
    setActiveTab("thesis");
    setThesisSubTab(nextThesisSubTab);
    syncRouteTab("thesis", nextThesisSubTab);
  };

  const openMainTab = (nextTab: TabId) => {
    if (nextTab === "monitoring") {
      setActiveTab("monitoring");
      syncRouteTab("monitoring", thesisSubTab);
      return;
    }
    setActiveTab("thesis");
    setThesisSubTab("thesis");
    syncRouteTab("thesis", "thesis");
  };

  const openPositionChanges = () => {
    const params = new URLSearchParams(searchParams.toString());
    params.delete("source");
    params.delete("first_check");
    params.set("tab", "monitoring");
    router.replace(`${pathname}?${params}`, { scroll: false });
  };

  // Keep browser back/forward navigation aligned with the selected section.
  // Internal actions can still switch sections immediately while the URL is
  // being replaced, so route changes only reconcile the same two state fields.
  useEffect(() => {
    const next = resolvePositionTabs(requestedTab);
    const timeoutId = window.setTimeout(() => {
      startTransition(() => {
        setActiveTab(next.activeTab);
        setThesisSubTab(next.thesisSubTab);
      });
    }, 0);

    return () => window.clearTimeout(timeoutId);
  }, [requestedTab]);

  const waitForRebuiltSignalMap = async (
    thesisId: string,
    previousMapId: string,
  ): Promise<ThesisDecompositionEnvelope | null> => {
    setDecompositionLoading(true);
    try {
      for (let attempt = 0; attempt < 30; attempt += 1) {
        if (attempt > 0) {
          await new Promise((resolve) => window.setTimeout(resolve, 2000));
        }
        const envelope = await api.get<ThesisDecompositionEnvelope>(`/api/theses/${thesisId}/decomposition`);
        if (envelope.decomposition?.id && envelope.decomposition.id !== previousMapId) {
          setDecompositionEnvelope(envelope);
          return envelope;
        }
      }
      toast.message("The signal map is still updating. It will appear when the rebuild finishes.");
      return null;
    } catch (error) {
      console.error(error);
      toast.error("Your update was saved, but the signal map could not be refreshed yet.");
      return null;
    } finally {
      setDecompositionLoading(false);
    }
  };

  useEffect(() => {
    let cancelled = false;

    async function load() {
      try {
        setHistoricalAudit(null);
        setHistoricalAuditThesisId(null);
        setDecompositionLoading(true);
        const workspace = await loadPositionWorkspace(api, ticker);
        if (cancelled) return;
        setHoldings(workspace.holdings);
        setTheses(workspace.theses);
        setOpenLoops(workspace.openLoops);
        setEvents(workspace.events);
        setConvictionLog(workspace.convictionLog);
        setUpcomingEarnings(workspace.upcomingEarnings);
        setOnboardingState(workspace.onboardingState);
        setAllGaps(workspace.monitoringGaps);
        setPulse(workspace.pulse);
        setReviewedItems(workspace.reviewedItems);
        setSupportingItems(workspace.supportingItems);
        setDecompositionEnvelope(workspace.decompositionEnvelope);
        if (workspace.activeThesis) {
          const latestThesis = workspace.activeThesis;
            // Background health check — detects recent earnings without requiring a monitoring event
            void api.post<HealthCheckResult>(`/api/theses/${latestThesis.id}/health-check`)
              .then(setHealthCheck)
              .catch(() => null);
        }
        // Auto-switch to monitoring if there are unreviewed events
        if (!initialRequestedTab.current && workspace.events.some((event) => !event.review_action)) {
          setActiveTab("monitoring");
        }
      } catch (err) {
        if (!cancelled) console.error(err);
      } finally {
        if (!cancelled) {
          setDecompositionLoading(false);
          setLoading(false);
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [ticker]);

  useEffect(() => {
    if (loading || editing || (!editRequested && !guidedSetupRequested)) return;

    const timeoutId = window.setTimeout(() => {
      startTransition(() => {
        setActiveTab("thesis");
        setThesisSubTab("thesis");
        setGuidedSetupActive(
          guidedSetupRequested || !activeThesis || activeThesis.status === "draft",
        );
        setEditSession({ base: activeThesis });
      });

      // Consume the one-shot command so saving the edit does not reopen it.
      const params = new URLSearchParams(searchParams.toString());
      params.delete("edit");
      params.delete("setup");
      params.delete("variant");
      const query = params.toString();
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    }, 0);

    return () => window.clearTimeout(timeoutId);
  }, [activeThesis, editRequested, editing, guidedSetupRequested, loading, pathname, router, searchParams]);

  useEffect(() => {
    if (
      loading ||
      hasPromptedBlindSpotEditor ||
      editing ||
      !fromBlindSpot ||
      activeThesis ||
      latestInvalidatedThesis
    ) {
      return;
    }

    const timeoutId = window.setTimeout(() => {
      startTransition(() => {
        setActiveTab("thesis");
        setGuidedSetupActive(true);
        setEditSession({});
        setHasPromptedBlindSpotEditor(true);
      });
    }, 0);

    return () => window.clearTimeout(timeoutId);
  }, [
    activeThesis,
    editing,
    fromBlindSpot,
    hasPromptedBlindSpotEditor,
    latestInvalidatedThesis,
    loading,
  ]);

  useEffect(() => {
    if (
      loading ||
      editing ||
      !fromSimulateCheckpoint ||
      !checkpointDraft ||
      activeThesis
    ) {
      return;
    }

    const timeoutId = window.setTimeout(() => {
      startTransition(() => {
        setActiveTab("thesis");
        setGuidedSetupActive(true);
        setEditSession({});
      });
    }, 0);

    return () => window.clearTimeout(timeoutId);
  }, [activeThesis, checkpointDraft, editing, fromSimulateCheckpoint, loading]);

  // The coverage record is committed together with the findings, including when
  // the pass finishes without an event. A quiet check should finish polling too.
  useEffect(() => {
    if (loading || !firstCheckThesisId || !firstCheckHoldingId) return;

    let cancelled = false;
    let attempts = 0;
    let timer: number | undefined;
    const maxAttempts = 37; // Three minutes at five-second intervals.

    const poll = async () => {
      attempts += 1;
      try {
        const passes = await api.get<EvidenceCheckPass[]>(`/api/monitoring/theses/${firstCheckThesisId}/coverage/passes?live_only=true&limit=1`);
        if (cancelled) return;
        const pass = latestEvidenceCheck(passes, firstCheckThesisId, caseChangedAt);
        if (pass) {
          const [fresh, freshPulse, freshSupporting] = await Promise.all([
            api.get<MonitoringEvent[]>(`/api/monitoring/holdings/${firstCheckHoldingId}/events`),
            api.get<PortfolioPulse>("/api/portfolio/pulse").catch(() => null),
            api.get<SupportingItem[]>(`/api/monitoring/holdings/${firstCheckHoldingId}/supporting`).catch(() => null),
          ]);
          if (cancelled) return;
          void invalidateOverview();
          setEvents(fresh);
          if (freshSupporting) setSupportingItems(freshSupporting);
          if (freshPulse) {
            setPulse(freshPulse.pulses.find((item) => item.holding_id === firstCheckHoldingId) ?? null);
            void mutateSWR("/api/portfolio/pulse", freshPulse, { revalidate: false });
          }
          setFirstCheck({ thesisId: firstCheckThesisId, caseChangedAt, pass, stoppedWaiting: false });
          return;
        }
      } catch {
        // A dropped request does not mean the evidence check failed.
      }
      if (!cancelled) {
        if (attempts < maxAttempts) timer = window.setTimeout(poll, 5000);
        else setFirstCheck({ thesisId: firstCheckThesisId, caseChangedAt, pass: null, stoppedWaiting: true });
      }
    };

    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [loading, firstCheckHoldingId, firstCheckThesisId, caseChangedAt, firstCheckRefresh, mutateSWR, invalidateOverview]);

  useEffect(() => {
    if (!activeThesis) return;
    if (!decompositionEnvelope || !["confirmed", "partially_confirmed"].includes(decompositionEnvelope.status)) return;
    if (currentHistoricalAudit && currentHistoricalAudit.status !== "pending") return;

    const thesisId = activeThesis.id;
    let cancelled = false;
    let attempts = 0;
    const FAST_ATTEMPTS = 20;
    const MAX_ATTEMPTS = 40; // ~60s fast, then slow retries through the 10m stale-job window

    const poll = async () => {
      attempts += 1;
      try {
        const result = await api.get<HistoricalAuditResponse>(
          `/api/theses/${thesisId}/historical-audit`
        );
        if (cancelled) return;
        setHistoricalAuditThesisId(thesisId);
        setHistoricalAudit(result);
        if (result.status !== "pending") return;
      } catch {
        // silently ignore — audit card is non-critical
      }
      if (!cancelled && attempts < MAX_ATTEMPTS) {
        timer = window.setTimeout(poll, attempts < FAST_ATTEMPTS ? 3000 : 30000);
      }
    };

    let timer: number | undefined;
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeThesis?.id, currentHistoricalAudit?.status, decompositionEnvelope?.status, historicalAuditThesisId]); // eslint-disable-line react-hooks/exhaustive-deps

  const runHealthCheck = async (thesisId: string) => {
    try {
      setHealthCheckLoading(true);
      const result = await api.post<HealthCheckResult>(`/api/theses/${thesisId}/health-check`);
      setHealthCheck(result);
    } catch (err) {
      console.error("Health check failed:", err);
    } finally {
      setHealthCheckLoading(false);
    }
  };

  const cacheCurrentCase = (holdingId: string, thesis?: Thesis) => mutateSWR<Thesis[]>(
    "/api/theses/current",
    cached => {
      if (!cached) return cached;
      const others = cached.filter(item => item.holding_id !== holdingId);
      return thesis ? [thesis, ...others] : others;
    },
    { revalidate: false },
  );

  const clearPriorEvidence = () => {
    setSupportingItems([]);
    setReviewedItems([]);
    setHealthCheck(null);
    setHistoricalAudit(null);
    setHistoricalAuditThesisId(null);
  };

  const refreshCurrentThesis = async () => {
    if (!holding) return;
    const refreshed = await api.get<Thesis[]>(`/api/theses/holding/${holding.id}`);
    const current = selectActiveThesis(refreshed);
    if (current?.id !== activeThesis?.id || current?.case_changed_at !== activeThesis?.case_changed_at) {
      clearPriorEvidence();
    }
    setTheses(refreshed);
    void cacheCurrentCase(holding.id, current);
    return current;
  };

  const refreshEvents = async () => {
    if (!holding) return;
    const refreshed = await api.get<MonitoringEvent[]>(`/api/monitoring/holdings/${holding.id}/events`);
    setEvents(refreshed);
    return refreshed;
  };

  const refreshConvictionLog = async () => {
    if (!holding) return;
    try {
      setConvictionLogLoading(true);
      const refreshed = await api.get<ConvictionLogResponse>(`/api/portfolio/holdings/${holding.id}/conviction-log`);
      setConvictionLog(refreshed);
    } catch (error) {
      console.error(error);
    } finally {
      setConvictionLogLoading(false);
    }
  };

  const refreshOpenLoops = async () => {
    if (!holding) return;
    void invalidateOverview();
    const refreshed = await api.get<DashboardOpenLoop[]>(`/api/dashboard/open-loops?holding_id=${holding.id}`);
    setOpenLoops(refreshed);
  };

  const handleAssist = async (draft: {
    why_own_it: string;
    must_remain_true: string;
    what_would_change_my_mind: string;
  }): Promise<ThesisAssistResponse> => {
    if (!holding) throw new Error("Holding not found");
    return api.post<ThesisAssistResponse>("/api/theses/assist", {
      holding_id: holding.id,
      draft_text: draft.why_own_it,
      why_own_it: draft.why_own_it,
      must_remain_true: draft.must_remain_true,
      what_would_change_my_mind: draft.what_would_change_my_mind,
    });
  };

  const handleSave = async (data: {
    thesis_kind: "company";
    why_own_it: string;
    must_remain_true: string | null;
    what_would_change_my_mind: string;
    confidence: "high" | "medium" | "low";
    review_cadence_days: number;
    ai_summary: string | null;
    interpretation: Record<string, unknown> | null;
    source: "user" | "ai_assisted";
    status: "active";
  }, options: { continueSetup?: boolean } = {}): Promise<Thesis | null> => {
    if (!holding || !editSession) return null;
    const previousMapId = decompositionEnvelope?.decomposition?.id ?? null;
    let savedThesis: Thesis;
    try {
      savedThesis = await savePositionCase(api, holding.id, editSession.base, activeThesis, data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setEditSession(current => current === editSession ? { ...current, conflict: true } : current);
        toast.error(caseConflictMessage);
      } else {
        toast.error("Couldn’t save your reason. Please try again.");
      }
      return null;
    }
    const caseTextChanged = activeThesis && (
      savedThesis.case_changed_at !== activeThesis.case_changed_at ||
      savedThesis.thesis_kind !== activeThesis.thesis_kind ||
      savedThesis.why_own_it !== activeThesis.why_own_it ||
      savedThesis.must_remain_true !== activeThesis.must_remain_true ||
      savedThesis.what_would_change_my_mind !== activeThesis.what_would_change_my_mind
    );
    setTheses(current => [savedThesis, ...current.filter(t => t.id !== savedThesis.id)]);
    void cacheCurrentCase(holding.id, savedThesis);
    if (!activeThesis || caseTextChanged) clearPriorEvidence();
    if (!previousMapId || caseTextChanged) setDecompositionEnvelope(null);
    clearPreActionCheckpointDraft(ticker);
    if (previousMapId && caseTextChanged && !options.continueSetup) {
      void waitForRebuiltSignalMap(savedThesis.id, previousMapId);
    }
    void runHealthCheck(savedThesis.id);
    if (options.continueSetup) {
      setGuidedPreviousMapId(caseTextChanged ? previousMapId : null);
      setGuidedReuseExistingMap(Boolean(previousMapId && !caseTextChanged));
    } else {
      setEditSession(null);
      setShowCounterThesis(true);
      setShowAnalysis(true);
      openThesisSubTab("thesis");
      setNextStepNotice(buildPostSaveNotice({
        investorProfile: onboardingState?.investor_profile ?? null,
        blindSpotStart: fromBlindSpot && !activeThesis && !latestInvalidatedThesis,
      }));
    }
    void Promise.allSettled([refreshConvictionLog(), refreshOpenLoops(), refreshPulse(holding.id)]);
    return savedThesis;
  };

  const handleInvalidate = async () => {
    if (!activeThesis) return;
    try {
      const updated = await api.post<Thesis>(`/api/theses/${activeThesis.id}/invalidate`, { reason: invalidateReason });
      setTheses(theses.map((t) => (t.id === updated.id ? updated : t)));
      void cacheCurrentCase(updated.holding_id);
      clearPriorEvidence();
      setDecompositionEnvelope(null);
      setInvalidateOpen(false);
      setInvalidateReason("");
      await Promise.all([refreshConvictionLog(), refreshOpenLoops()]);
    } catch (err) {
      console.error(err);
    }
  };

  const handleReaffirm = async () => {
    if (!activeThesis) return;
    try {
      setReaffirming(true);
      const updated = await api.post<Thesis>(`/api/theses/${activeThesis.id}/reaffirm`);
      setTheses(theses.map((t) => (t.id === updated.id ? updated : t)));
      await Promise.all([refreshConvictionLog(), refreshOpenLoops()]);
    } catch (err) {
      console.error(err);
    } finally {
      setReaffirming(false);
    }
  };

  const generateDecompositionForThesis = async (
    thesisId: string,
    options: { navigate?: boolean } = {},
  ): Promise<ThesisDecompositionEnvelope | null> => {
    const navigate = options.navigate ?? true;
    try {
      setDecompositionLoading(true);
      const envelope = await api.post<ThesisDecompositionEnvelope>(`/api/theses/${thesisId}/decompose`);
      setDecompositionEnvelope(envelope);
      if (navigate) {
        openThesisSubTab("signals");
        setNextStepNotice(buildPostDecompositionNotice(envelope, onboardingState?.investor_profile ?? null));
      }
      await refreshCurrentThesis();
      return envelope;
    } catch (error) {
      const message = getErrorMessage(error, "Failed to generate thesis signals");
      setDecompositionEnvelope({ status: "failed", message, decomposition: null });
      return { status: "failed", message, decomposition: null };
    } finally {
      setDecompositionLoading(false);
    }
  };

  const handleGenerateDecomposition = async () => {
    if (!activeThesis) return;
    await generateDecompositionForThesis(activeThesis.id);
  };

  const confirmDecompositionForThesis = async (
    thesisId: string,
    payload: ConfirmDecompositionRequest,
    options: { navigate?: boolean } = {},
  ): Promise<ThesisDecompositionEnvelope | null> => {
    const navigate = options.navigate ?? true;
    setHistoricalAuditThesisId(thesisId);
    setHistoricalAudit({ status: "pending", results: null });
    try {
      setDecompositionSaving(true);
      const envelope = await api.post<ThesisDecompositionEnvelope>(`/api/theses/${thesisId}/decomposition/confirm`, payload);
      const confirmedSignalCount =
        envelope.decomposition?.claims.reduce(
          (sum, claim) =>
            sum +
            claim.entities.reduce(
              (entitySum, entity) => entitySum + entity.signals.filter((signal) => signal.active).length,
              0,
            ),
          0,
        ) ?? 0;
      setDecompositionEnvelope(envelope);
      if (navigate) {
        openMainTab("monitoring");
        setNextStepNotice(buildPostConfirmationNotice(confirmedSignalCount));
      }
      await refreshCurrentThesis();
      await Promise.all([refreshConvictionLog(), refreshOpenLoops()]);
      return envelope;
    } catch {
      toast.error("Couldn’t save your checks. Please try again.");
      return null;
    } finally {
      setDecompositionSaving(false);
    }
  };

  const handleConfirmDecomposition = async (payload: ConfirmDecompositionRequest) => {
    if (!activeThesis) return;
    await confirmDecompositionForThesis(activeThesis.id, payload);
  };

  const handleDelete = async () => {
    if (!holding) return;
    try {
      setDeleteLoading(true);
      await api.delete(`/api/portfolio/holdings/${holding.id}`);
      toast.success("Position removed");
      router.push("/dashboard");
    } catch {
      toast.error("Couldn’t remove the position. Please try again.");
      setDeleteConfirming(false);
    } finally {
      setDeleteLoading(false);
    }
  };

  const handleFlagEvent = async (eventId: string) => {
    try {
      await api.post(`/api/monitoring/events/${eventId}/review`, { action: "not_relevant" });
    } catch (error) {
      toast.error(error instanceof Error && error.message === "This evidence was already reviewed."
        ? "This evidence was already reviewed." : "Couldn’t remove this update. Please try again.");
    }
    await Promise.allSettled([
      refreshEvents(), refreshConvictionLog(), refreshOpenLoops(), refreshCurrentThesis(),
      holding ? refreshPulse(holding.id) : Promise.resolve(),
    ]);
  };

  const handleCheckInComplete = async (
    result: SubmitClaimReviewsResponse,
    thesisAction: "keep_lowered" | "rewrite" | "invalidate" | null,
  ) => {
    const [portfolioPulse, , , refreshedThesis] = await Promise.all([
      holding ? refreshPulse(holding.id) : null,
      refreshEvents(),
      refreshConvictionLog(),
      refreshCurrentThesis(),
      refreshOpenLoops(),
    ]);
    const refreshedPulse = portfolioPulse?.pulses.find(row => row.holding_id === holding?.id);
    const resolved = refreshedPulse ? refreshedPulse.unresolved_event_count === 0 : null;
    if (thesisAction === "invalidate") {
      openThesisSubTab("thesis");
      setNextStepNotice(buildPostInvalidationNotice(onboardingState?.investor_profile ?? null));
    } else if (thesisAction === "rewrite") {
      openThesisSubTab("thesis");
      if (refreshedThesis) beginEditing(false, refreshedThesis);
    } else {
      const next = holding && convictionLog?.review_count === 0 && result.thesis_status === "active"
        ? afterFirstReview(holdings, portfolioPulse, holding.id) : null;
      setNextStepNotice(next ? { eyebrow: "Next step", ...next } : null);
    }
    try {
      window.sessionStorage.setItem(
        "dashboard_recent_review",
        JSON.stringify({
          holding_id: holding?.id,
          ticker: holding?.ticker,
          action: thesisAction ?? "check_in",
          assumption_label: null,
          resolved_all: resolved,
          thesis_status: result.thesis_status,
          saved_at: new Date().toISOString(),
        }),
      );
    } catch { /* A blocked tab store must not turn a saved review into a failed one. */ }
  };

  const handleAddManualNote = async (content: string) => {
    if (!holding) return;
    try {
      setNoteSaving(true);
      await api.post(`/api/portfolio/holdings/${holding.id}/conviction-log`, { content });
      await Promise.all([refreshConvictionLog(), refreshOpenLoops()]);
      toast.success("Note saved");
    } catch (error) {
      console.error(error);
      toast.error("Could not save the note");
      throw error;
    } finally {
      setNoteSaving(false);
    }
  };

  const handleCheckNowComplete = async (result: CheckNowResponse) => {
    void invalidateOverview();
    await refreshEvents();
    await refreshCurrentThesis();
    if (holding) {
      await refreshPulse(holding.id);
      // The relevance filter can produce fresh reviewed-but-dropped items on
      // this same pass, so pull them alongside events/pulse — otherwise the
      // 'Reviewed this week' block stays stale until a full reload.
      const [nextReviewed, nextSupporting] = await Promise.all([
        api.get<ReviewedItem[]>(`/api/monitoring/holdings/${holding.id}/reviewed`)
          .catch(() => [] as ReviewedItem[]),
        api.get<SupportingItem[]>(`/api/monitoring/holdings/${holding.id}/supporting`)
          .catch(() => [] as SupportingItem[]),
      ]);
      setReviewedItems(nextReviewed);
      setSupportingItems(nextSupporting);
    }
    openMainTab("monitoring");
    if (firstCheckThesisId) {
      setFirstCheckRefresh((current) => current + 1);
      return;
    }
    setNextStepNotice(buildCheckNowNotice(result));
  };

  // ── Loading ──────────────────────────────────────────────────────────────

  if (loading) return (
    <div className="min-h-[calc(100vh-84px)] animate-pulse">
      <div className="sticky top-[84px] z-20 bg-background border-b border-border/60">
        <div className="max-w-5xl mx-auto px-6 lg:px-10">
          <div className="flex items-center justify-between pt-4 pb-2">
            <div className="h-2.5 w-20 bg-muted rounded" />
            <div className="h-7 w-24 bg-muted rounded" />
          </div>
          <div className="flex items-end justify-between gap-6 pb-3">
            <div>
              <div className="h-14 w-32 bg-muted rounded" />
              <div className="h-3 w-40 bg-muted rounded mt-2" />
            </div>
            <div className="text-right space-y-1.5">
              <div className="h-8 w-28 bg-muted rounded" />
              <div className="h-4 w-20 bg-muted rounded" />
            </div>
          </div>
          <div className="flex gap-1 pb-3">
            <div className="h-3 w-20 bg-muted/60 rounded" />
            <div className="h-3 w-24 bg-muted/40 rounded ml-3" />
          </div>
          <div className="flex gap-6 pb-0.5">
            <div className="h-8 w-24 bg-muted/50 rounded" />
            <div className="h-8 w-24 bg-muted/30 rounded" />
          </div>
        </div>
      </div>
      <div className="max-w-5xl mx-auto px-6 lg:px-10 py-8 space-y-4">
        <div className="flex gap-6 mb-2">
          <div className="h-3 w-14 bg-muted rounded" />
          <div className="h-3 w-14 bg-muted/50 rounded" />
          <div className="h-3 w-10 bg-muted/40 rounded" />
        </div>
        <div className="border border-border/60 bg-card rounded-sm p-6 space-y-4">
          <div className="h-3 w-16 bg-muted rounded" />
          <div className="space-y-2">
            <div className="h-4 w-full bg-muted rounded" />
            <div className="h-4 w-5/6 bg-muted rounded" />
            <div className="h-4 w-3/4 bg-muted rounded" />
          </div>
          <div className="grid grid-cols-3 gap-3 pt-2">
            {[1, 2, 3].map(i => (
              <div key={i} className="h-16 bg-muted/40 rounded" />
            ))}
          </div>
        </div>
        <div className="border border-border/60 bg-card/50 rounded-sm p-5 space-y-3">
          <div className="h-3 w-20 bg-muted rounded" />
          {[1, 2].map(i => (
            <div key={i} className="border border-border/40 p-3 rounded-sm space-y-2">
              <div className="flex items-center gap-2">
                <div className="h-2 w-2 bg-muted rounded-full" />
                <div className="h-3 w-32 bg-muted rounded" />
              </div>
              <div className="h-2.5 w-5/6 bg-muted/60 rounded ml-4" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );

  if (!holding) return (
    <div className="max-w-4xl mx-auto px-8 py-8">
      <p className="text-sm text-muted-foreground">Holding not found for ticker {ticker}</p>
    </div>
  );

  // ── Derived state ────────────────────────────────────────────────────────

  const cost = holding.quantity * holding.average_cost_basis;
  // No market price yet (manual add not synced, or data fetch failed) — don't
  // render a misleading £0.00 / -100%; show a neutral "unavailable" instead.
  const hasPrice = (holding.current_value ?? 0) > 0 || (holding.current_price ?? 0) > 0;
  const value = holding.current_value || 0;
  const pnl = value - cost;
  const pnlPct = cost > 0 ? ((pnl / cost) * 100).toFixed(1) : "0.0";
  const thesisInsights = getThesisInsights(
    activeThesis,
    events,
    onboardingState?.investor_profile ?? null,
  );
  const copy = positionCopy(onboardingState?.investor_profile ?? null);
  const recentEarningsEvent =
    events.find(
      (e) => ["earnings_surprise", "earnings_call_transcript"].includes(e.event_type) && !e.review_action && isRecentEvent(e.created_at, 14),
    ) ?? null;

  // Show the post-earnings review prompt only off an actual recent earnings event
  // (gated to 14 days and cleared once reviewed). The old fallback keyed off
  // health_check.recent_earnings_surprise_pct, which is just last quarter's
  // standing surprise with no recency bound — so the prompt never went away, even
  // after running a check or when the next report was months out.
  const showEarningsBanner = Boolean(recentEarningsEvent);
  const hasSignals = Boolean(decompositionEnvelope?.decomposition);
  const hasActiveSignals =
    decompositionEnvelope?.decomposition?.claims.some((claim) =>
      claim.entities.some((entity) => entity.signals.some((signal) => signal.active)),
    ) ?? false;
  const needsSignalReview =
    decompositionEnvelope?.decomposition?.claims.some((claim) =>
      claim.entities.some((entity) =>
        (entity.confirmation_required && entity.user_confirmed == null) ||
        entity.signals.some((signal) => signal.confirmation_required && signal.user_confirmed == null),
      ),
    ) ?? false;
  const watchHints = Array.isArray(activeThesis?.interpretation?.watch_hints)
    ? activeThesis.interpretation.watch_hints.filter((hint): hint is Record<string, unknown> => typeof hint === "object" && hint !== null)
    : [];
  const monitoringPreviewItems = getMonitoringPreviewItems(decompositionEnvelope, watchHints);
  const earningsWatchList = watchHints.map((h) => describeWatchHint(h)).filter((h): h is string => Boolean(h)).slice(0, 3);
  // Claim reviews, not raw event rows, are the unit of action. Most evidence
  // deliberately keeps review_action=null and would otherwise stay "new"
  // forever even after its claim was reviewed.
  const pendingDecisionCount =
    pulse?.pulse_basis === "evidence" && pulse.pulse_status === "review"
      ? pulse.unresolved_event_count
      : 0;
  const decisionPrompt = getDecisionPrompt(
    activeThesis,
    events,
    onboardingState?.investor_profile ?? null,
  );
  const thesisHandoffPrompt = getThesisHandoffPrompt({
    hasThesis: Boolean(activeThesis),
    hasSignals,
    hasActiveSignals,
    needsSignalReview,
    investorProfile: onboardingState?.investor_profile ?? null,
  });
  const thesisLabel =
    onboardingState?.investor_profile === "thesis_driven"
      ? "thesis"
      : onboardingState?.investor_profile === "hearsay_driven"
        ? "reason"
        : "reason";

  const activeSignalCount =
    decompositionEnvelope?.decomposition?.claims.reduce(
      (sum, claim) =>
        sum +
        claim.entities.reduce(
          (entitySum, entity) => entitySum + entity.signals.filter((signal) => signal.active).length,
          0,
        ),
      0,
    ) ?? 0;
  const sections: { id: PositionSectionId; label: string; badge?: number | string }[] = [
    { id: "reason", label: "Reason" },
    { id: "changes", label: "Changes", badge: pendingDecisionCount > 0 ? pendingDecisionCount : undefined },
    { id: "checks", label: "Checks", badge: activeSignalCount > 0 ? activeSignalCount : undefined },
    { id: "history", label: "History", badge: (convictionLog?.entries.length ?? 0) > 0 ? convictionLog!.entries.length : undefined },
  ];
  const activeSection: PositionSectionId =
    activeTab === "monitoring"
      ? "changes"
      : thesisSubTab === "signals"
        ? "checks"
        : thesisSubTab === "log"
          ? "history"
          : "reason";
  const openPositionSection = (section: PositionSectionId) => {
    if (section === "changes") {
      openMainTab("monitoring");
      return;
    }
    openThesisSubTab(section === "checks" ? "signals" : section === "history" ? "log" : "thesis");
  };
  const invalidatedTheses = theses.filter((t) => t.status === "invalidated");
  const blindSpotArrivalCopy = getBlindSpotArrivalCopy(onboardingState?.investor_profile ?? null);
  const editorSeedThesis = editSession?.base ?? latestInvalidatedThesis ?? null;
  const stalePressure = getCaseReviewPressure(activeThesis);
  const editorMode: "write" | "first_write" | "tighten" | "rewrite" =
    !activeThesis && latestInvalidatedThesis
      ? "rewrite"
      : !activeThesis && fromBlindSpot
        ? "first_write"
      : activeThesis && thesisInsights.qualityLabel === "Weak signals"
        ? "tighten"
        : "write";
  const firstWriteGuide = latestInvalidatedThesis
    ? {
        eyebrow: onboardingState?.investor_profile === "thesis_driven" ? "Rewrite from the last thesis" : "Rewrite from the last reason",
        title:
          onboardingState?.investor_profile === "thesis_driven"
            ? "Keep the part of the thesis you still believe. Replace the part that already broke."
            : "Keep the part of the reason you still believe. Replace the part that no longer holds.",
        body:
          onboardingState?.investor_profile === "thesis_driven"
            ? "Start from the previous thesis, remove the failed assumption, and write the version you would still buy today."
            : "Start from the previous reason, remove the part that no longer holds, and write the version you would still buy today.",
        cta: onboardingState?.investor_profile === "thesis_driven" ? "Rewrite the thesis" : "Rewrite the reason",
      }
    : {
        eyebrow: onboardingState?.investor_profile === "hearsay_driven" ? "Turn the reason into a system" : "Turn the position into a system",
        title:
          onboardingState?.investor_profile === "hearsay_driven"
            ? "Write the reason that tells PenKeep what to watch."
            : "Write the thesis that tells penKeep what to watch.",
        body:
          onboardingState?.investor_profile === "hearsay_driven"
            ? "Once the reason is explicit, this page becomes a real review surface."
            : "Once the thesis is explicit, this page becomes a real review surface.",
        cta: copy.noReasonCta,
      };
  const firstWriteChecklist =
    onboardingState?.investor_profile === "hearsay_driven"
      ? [
          { label: "Why this is in the portfolio", detail: "Name the business reason, in one or two sentences." },
          { label: "What must stay true", detail: "List the condition that would keep your confidence intact." },
          { label: "What would break it", detail: "Define the evidence that should force a rethink." },
        ]
      : [
          { label: "Why you own it", detail: "Write the core belief that makes this position worth holding." },
          { label: "What must remain true", detail: "Spell out the assumption that should stay intact." },
          { label: "What would change your mind", detail: "Define the evidence that should trigger a real decision." },
        ];
  const firstWriteUnlocks =
    onboardingState?.investor_profile === "hearsay_driven"
      ? [
          "Signals get matched to the reason instead of just price swings.",
          "Review prompts land when the business picture changes, not just the chart.",
          "The next digest explains what matters for this position in plain language.",
        ]
      : [
          "Signals get tied to explicit assumptions instead of generic headlines.",
          "Review prompts fire when evidence touches your thesis, not just the share price.",
          "The next digest reads like a portfolio memo, not just an alert feed.",
        ];
  const suppressSecondaryThesisPrompts = Boolean(decisionPrompt || showEarningsBanner || fromOnboarding);

  // Keep the position header focused on one decision at a time. Several
  // independent data sources can be true together (for example, an earnings
  // event and a pending thesis decision), but stacking banners makes the next
  // action ambiguous.
  const showDecisionBanner = Boolean(
    !editing && activeTab !== "monitoring" && pendingDecisionCount === 0 && decisionPrompt && activeThesis && !nextStepNotice,
  );
  const showBlindSpotBanner = Boolean(
    fromBlindSpot && !activeThesis && !editing && !nextStepNotice && !showDecisionBanner,
  );
  const showFirstCheck = Boolean(!editing && firstCheckThesisId && activeTab === "monitoring");
  const showRecentEarningsBanner = Boolean(
    !editing && showEarningsBanner && !nextStepNotice && !showDecisionBanner && !showBlindSpotBanner && !showFirstCheck,
  );
  const showUpcomingEarningsBanner = Boolean(
    !editing &&
      activeThesis &&
      upcomingEarnings &&
      upcomingEarnings.days_until <= 14 &&
      !nextStepNotice &&
      !showDecisionBanner &&
      !showBlindSpotBanner &&
      !showFirstCheck &&
      !showRecentEarningsBanner,
  );

  const handleNextStepAction = () => {
    if (!nextStepNotice?.action) return;
    const action = nextStepNotice.action;
    setNextStepNotice(null);
    if (action === "edit") {
      beginEditing();
      openThesisSubTab("thesis");
      return;
    }
    if (action === "generate_signals") {
      openThesisSubTab("signals");
      void handleGenerateDecomposition();
      return;
    }
    if (action === "confirm_signals") {
      openThesisSubTab("signals");
      return;
    }
    openMainTab("monitoring");
  };

  // ── Render ───────────────────────────────────────────────────────────────

  return (
    <div className="min-h-[calc(100vh-84px)]">

      {/* ── Sticky header ────────────────────────────────────────────────── */}
      {!guidedSetupActive && (
        <PositionHeader
          holding={holding}
          activeThesis={activeThesis}
          pulse={pulse}
          investorProfile={onboardingState?.investor_profile ?? null}
          hasPrice={hasPrice}
          value={value}
          pnl={pnl}
          pnlPct={pnlPct}
          stalePressure={stalePressure}
          sections={sections}
          activeSection={activeSection}
          compactForReview={activeSection === "changes" && pendingDecisionCount > 0}
          pendingDecisionCount={pendingDecisionCount}
          deleteConfirming={deleteConfirming}
          deleteLoading={deleteLoading}
          onDelete={handleDelete}
          onSetDeleteConfirming={setDeleteConfirming}
          onCheckNowComplete={handleCheckNowComplete}
          onSelectSection={openPositionSection}
          onOpenNote={() => setNoteOpen(true)}
        />
      )}

      <PositionNoteDialog
        open={noteOpen}
        onOpenChange={setNoteOpen}
        saving={noteSaving}
        onSave={handleAddManualNote}
      />

      {/* ── Contextual banners ───────────────────────────────────────────── */}
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-10">

        {showBlindSpotBanner && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-5 border border-amber-500/25 bg-amber-500/8 px-5 py-4 space-y-3"
          >
            <p className="ui-label text-amber-700">
              {blindSpotArrivalCopy.eyebrow}
            </p>
            <div className="space-y-1.5">
              <p className="type-title text-[1.35rem] leading-tight text-foreground">
                {blindSpotArrivalCopy.title}
              </p>
              <p className="font-sans text-sm text-foreground/80 leading-relaxed">
                {blindSpotArrivalCopy.body}
              </p>
            </div>
            <button
              onClick={() => beginEditing(true)}
              className="inline-flex items-center border border-amber-500/30 bg-background/72 px-3 py-2 ui-label rounded-md text-amber-800 transition-colors hover:border-amber-500/45"
            >
              {blindSpotArrivalCopy.cta}
            </button>
          </motion.div>
        )}

        {nextStepNotice && !editing && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-5 border border-primary/20 bg-primary/5 px-5 py-4 space-y-3"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-2">
                <p className="ui-label text-primary">
                  {nextStepNotice.eyebrow}
                </p>
                <div className="space-y-1">
                  <p className="type-title text-[1.35rem] leading-tight text-foreground">
                    {nextStepNotice.title}
                  </p>
                  <p className="font-sans text-sm text-foreground/80 leading-relaxed">
                    {nextStepNotice.body}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setNextStepNotice(null)}
                className="inline-flex items-center border border-border/60 bg-background/72 px-3 py-2 ui-label text-muted-foreground transition-colors hover:border-border hover:text-foreground"
              >
                Dismiss
              </button>
            </div>
            {nextStepNotice.href && <Link className="inline-flex min-h-10 items-center text-sm font-medium text-primary underline underline-offset-4"
              href={nextStepNotice.href}>{nextStepNotice.ctaLabel}</Link>}
            {nextStepNotice.ctaLabel && nextStepNotice.action && (
              <button
                onClick={handleNextStepAction}
                className="inline-flex items-center border border-primary/30 bg-background/72 px-3 py-2 ui-label rounded-md text-primary transition-colors hover:border-primary/45"
              >
                {nextStepNotice.ctaLabel}
              </button>
            )}
          </motion.div>
        )}

        {showDecisionBanner && decisionPrompt && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            className={`mt-5 border px-5 py-4 space-y-3 ${decisionPrompt.tone}`}
          >
            <p className="ui-label text-foreground/70">
              {decisionPrompt.eyebrow}
            </p>
            <div className="space-y-1.5">
              <p className="type-title text-[1.35rem] leading-tight text-foreground">
                {decisionPrompt.title}
              </p>
              <p className="font-sans text-sm text-foreground/80 leading-relaxed">
                {decisionPrompt.body}
              </p>
            </div>
            <button
              onClick={() => {
                if (decisionPrompt.action === "edit") {
                  beginEditing();
                  openThesisSubTab("thesis");
                  return;
                }
                openMainTab("monitoring");
              }}
              className="ui-label text-primary hover:text-primary/80 transition-colors"
            >
              {decisionPrompt.ctaLabel}
            </button>
          </motion.div>
        )}

        {showUpcomingEarningsBanner && upcomingEarnings && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-5 border border-sky-500/25 bg-sky-500/8 px-5 py-4 space-y-3"
          >
            <div className="flex items-center gap-3">
              <span className="ui-label text-sky-700">
                ● Earnings in {upcomingEarnings.days_until === 0 ? "today" : upcomingEarnings.days_until === 1 ? "tomorrow" : `${upcomingEarnings.days_until} days`}
              </span>
              <span className="text-xs text-muted-foreground">{formatDate(upcomingEarnings.report_date)}</span>
            </div>
            {earningsWatchList.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {earningsWatchList.map((item) => (
                  <span key={item} className="font-sans text-xs text-foreground/70 border border-border/60 bg-card px-3 py-1">
                    {item}
                  </span>
                ))}
              </div>
            ) : (
              <p className="font-sans text-xs text-muted-foreground">
                {copy.earningsEmpty}
              </p>
            )}
          </motion.div>
        )}

        {showRecentEarningsBanner && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            className="mt-5 border border-amber-500/25 bg-amber-500/8 px-5 py-4 space-y-4"
          >
            <div>
              <span className="ui-label text-amber-700">
                ● Earnings just landed
              </span>
              <p className="font-sans text-sm text-foreground/80 leading-relaxed mt-1">
                {recentEarningsEvent
                  ? (recentEarningsEvent.ai_analysis || recentEarningsEvent.evidence_summary || recentEarningsEvent.summary)
                  : healthCheck?.recent_earnings_surprise_pct !== null && healthCheck?.recent_earnings_surprise_pct !== undefined
                    ? `${cleanTicker(ticker)} reported earnings with a ${healthCheck.recent_earnings_surprise_pct > 0 ? "+" : ""}${healthCheck.recent_earnings_surprise_pct.toFixed(1)}% surprise. ${copy.postEarningsReview}`
                    : `${cleanTicker(ticker)} recently reported earnings. ${copy.postEarningsReview}`
                }
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => setShowEarningsReview(true)}
                className="ui-label rounded-md border border-amber-600/40 text-amber-700 bg-amber-50 hover:bg-amber-100 px-4 py-2 transition-colors"
              >
                {onboardingState?.investor_profile === "thesis_driven"
                  ? "Review thesis step by step →"
                  : onboardingState?.investor_profile === "hearsay_driven"
                    ? "Review the reason step by step →"
                    : "Review reason step by step →"}
              </button>
            </div>
          </motion.div>
        )}
      </div>

      {showEarningsReview && activeThesis && (
        <EarningsReviewModal
          thesisId={activeThesis.id}
          ticker={cleanTicker(ticker)}
          investorProfile={onboardingState?.investor_profile ?? null}
          onClose={() => setShowEarningsReview(false)}
        />
      )}

      {/* ── Tab content ─────────────────────────────────────────────────── */}
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-10">
        <AnimatePresence mode="wait">
          <motion.div
            key={editing ? "editor" : activeTab}
            initial={{ opacity: 0, y: 5 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -5 }}
            transition={{ duration: 0.16, ease: "easeOut" }}
            className="py-8 space-y-8"
          >

            {/* ─── THESIS TAB ──────────────────────────────────────────── */}
            {(activeTab === "thesis" || editing) && (
              <div hidden={activeTab !== "thesis"} className="space-y-8">
                {/* Action prompt */}
                {thesisInsights.canReaffirm && !editing && !suppressSecondaryThesisPrompts && (
                  <div className="product-panel border border-primary/20 bg-primary/[0.04] px-5 py-4 flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
                    <p className="font-sans text-sm text-foreground/80 leading-relaxed max-w-xl">
                      {thesisInsights.nextStep}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {activeThesis && thesisInsights.canReaffirm && (
                        <button
                          onClick={handleReaffirm}
                          disabled={reaffirming}
                          className="ui-label rounded-md border border-primary/40 text-primary px-4 py-2 hover:border-primary transition-colors disabled:opacity-40"
                        >
                          {reaffirming ? "Reaffirming…" : "Still holding"}
                        </button>
                      )}
                      {activeThesis && (
                        <button
                          onClick={() => setShowEarningsReview(true)}
                          className="ui-label border border-border text-muted-foreground hover:text-foreground px-4 py-2 transition-colors"
                        >
                          {copy.afterEarningsCta}
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {thesisHandoffPrompt && !editing && !suppressSecondaryThesisPrompts && (
                  <div className="product-panel bg-card px-5 py-4 flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
                    <div className="space-y-1">
                      <p className="font-sans text-sm text-foreground/90 leading-relaxed max-w-xl">
                        {thesisHandoffPrompt.title}
                      </p>
                      <p className="font-sans text-sm text-muted-foreground leading-relaxed max-w-xl">
                        {thesisHandoffPrompt.body}
                      </p>
                    </div>
                    <button
                      onClick={() => {
                        openThesisSubTab("signals");
                        if (thesisHandoffPrompt.action === "generate_signals") {
                          void handleGenerateDecomposition();
                        }
                      }}
                      className="ui-label rounded-md bg-primary text-white px-4 py-3 hover:bg-primary/90 transition-colors shrink-0"
                    >
                      {thesisHandoffPrompt.ctaLabel}
                    </button>
                  </div>
                )}

                {/* Editor */}
                {editSession?.conflict && (
                  <p role="alert" className="border border-red-500/25 bg-red-500/5 px-4 py-3 text-sm text-red-700">
                    {caseConflictMessage}
                  </p>
                )}
                {editing && guidedSetupActive && (
                  <GuidedThesisSetup
                    ticker={cleanTicker(ticker)}
                    thesis={editorSeedThesis}
                    initialDraft={checkpointDraft}
                    investorProfile={onboardingState?.investor_profile ?? null}
                    onAssist={handleAssist}
                    onSave={(data) => handleSave(data, { continueSetup: true })}
                    onGenerate={async (thesisId) => {
                      if (guidedReuseExistingMap && decompositionEnvelope?.decomposition) {
                        return decompositionEnvelope;
                      }
                      if (guidedPreviousMapId) {
                        const rebuilt = await waitForRebuiltSignalMap(thesisId, guidedPreviousMapId);
                        if (rebuilt) setGuidedPreviousMapId(null);
                        return rebuilt;
                      }
                      return generateDecompositionForThesis(thesisId, { navigate: false });
                    }}
                    onConfirm={(thesisId, payload) => confirmDecompositionForThesis(thesisId, payload, { navigate: false })}
                    onCancel={() => {
                      setGuidedPreviousMapId(null);
                      setGuidedReuseExistingMap(false);
                      setGuidedSetupActive(false);
                      setEditSession(null);
                    }}
                    onComplete={() => {
                      setGuidedPreviousMapId(null);
                      setGuidedReuseExistingMap(false);
                      setGuidedSetupActive(false);
                      setEditSession(null);
                      setShowCounterThesis(true);
                      setShowAnalysis(true);
                      openMainTab("monitoring");
                    }}
                  />
                )}

                {editing && !guidedSetupActive && (
                  <ThesisEditor
                    thesis={editorSeedThesis}
                    investorProfile={onboardingState?.investor_profile ?? null}
                    mode={editorMode}
                    initialDraft={checkpointDraft}
                    onSave={(data) => { void handleSave(data); }}
                    onAssist={handleAssist}
                    onCancel={() => {
                      setGuidedSetupActive(false);
                      setEditSession(null);
                    }}
                  />
                )}

                {/* ── Sub-tabs (when thesis exists and not editing) ───────── */}
                {activeThesis && !editing && (
                  <>
                    {arrivedOnDecisionTrail && thesisSubTab === "log" && (
                      <motion.div
                        initial={{ opacity: 0, y: -4 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="border border-sky-500/25 bg-sky-500/8 px-4 py-3"
                      >
                        <p className="ui-label text-sky-700">
                          Decision trail
                        </p>
                        <p className="mt-1 font-sans text-sm leading-relaxed text-foreground/82">
                          {onboardingState?.investor_profile === "hearsay_driven"
                            ? "This is the running memory for the position: which parts of the reason you kept trusting, questioned, or backed away from over time."
                            : "This is the running memory for the position: what you reaffirmed, what you dismissed, and where confidence changed over time."}
                        </p>
                      </motion.div>
                    )}

                    {/* ── Thesis sub-tab ──────────────────────────────────── */}
                    {thesisSubTab === "thesis" && (
                      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_18rem]">
                        <div className="space-y-6">
                          <ThesisCard
                            thesis={activeThesis}
                            decomposition={decompositionEnvelope?.decomposition ?? null}
                            investorProfile={onboardingState?.investor_profile ?? null}
                            monitoringGaps={allGaps.filter((g) => g.thesis_id === activeThesis.id)}
                            showMonitoringDetails={false}
                            onEdit={() => beginEditing(false)}
                            onInvalidate={() => setInvalidateOpen(true)}
                          />
                        </div>

                        <aside className="space-y-5 xl:sticky xl:top-[7.5rem]">
                          {openLoops.length > 0 && pendingDecisionCount === 0 && (
                            <OpenLoopsSection
                              loops={openLoops}
                              onDismiss={async (loopKey) => {
                                await api.post("/api/dashboard/open-loops/dismiss", {
                                  loop_key: loopKey,
                                  dismiss_for_days: 7,
                                });
                                setOpenLoops((current) => current.filter((loop) => loop.loop_key !== loopKey));
                                void invalidateOverview();
                                toast.success("Follow-up hidden for a week.");
                              }}
                            />
                          )}

                          {(healthCheck || healthCheckLoading || showCounterThesis) && (
                            <div className="product-panel p-5 sm:p-6">
                              <div className="space-y-2">
                                <div className="flex items-center gap-1">
                                  <p className="ui-label text-muted-foreground">
                                    Optional extra checks
                                  </p>
                                  <InfoTip label="Optional extra checks">
                                    Open a valuation check or the strongest argument against owning this position. These stay separate from your main view unless you choose to rewrite it.
                                  </InfoTip>
                                </div>
                                <p className="font-sans text-sm leading-relaxed text-foreground/78">
                                  Extra angles to test the position without interrupting the core {thesisLabel}.
                                </p>
                              </div>
                              <button
                                onClick={() => setShowAnalysis((s) => !s)}
                                className="mt-4 inline-flex items-center border border-primary/25 bg-background/72 px-3 py-2 ui-label rounded-md text-primary transition-colors hover:border-primary/45"
                              >
                                {showAnalysis ? "Hide checks" : "Show checks"}
                              </button>
                              {showAnalysis && (
                                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mt-4 space-y-4">
                                  {(healthCheck || healthCheckLoading) && (
                                    <ThesisHealthCheck result={healthCheck} loading={healthCheckLoading} investorProfile={onboardingState?.investor_profile ?? null} />
                                  )}
                                  {showCounterThesis && <CounterThesisCard thesisId={activeThesis.id} investorProfile={onboardingState?.investor_profile ?? null} />}
                                </motion.div>
                              )}
                            </div>
                          )}
                        </aside>
                      </div>
                    )}

                    {/* ── Signals sub-tab ─────────────────────────────────── */}
                    {thesisSubTab === "signals" && (
                      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_18rem]">
                        <div className="space-y-8">
                          {!decompositionEnvelope?.decomposition && (
                            !decompositionLoading && (
                              <div className="space-y-6">
                                {monitoringPreviewItems.length > 0 && (
                                  <div className="product-panel p-5 sm:p-6 space-y-4">
                                    <div className="space-y-1.5">
                                      <p className="ui-label text-muted-foreground">
                                        Saved watch rules
                                      </p>
                                      <p className="font-sans text-sm text-foreground/80 leading-relaxed">
                                        These rules are already there. Build checks that connect them to public evidence.
                                      </p>
                                    </div>
                                    <div className="grid gap-3">
                                      {monitoringPreviewItems.map((item) => (
                                        <div key={item.key} className="border border-border/60 bg-background/70 px-4 py-3 space-y-1.5">
                                          <p className="font-sans text-sm text-foreground">{item.label}</p>
                                          <p className="font-sans text-xs text-muted-foreground leading-relaxed">{item.detail}</p>
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                )}
                                <div className="py-6 text-center space-y-3">
                                  <p className="type-title text-xl text-foreground/50">
                                    No checks selected yet.
                                  </p>
                                  <p className="font-sans text-sm text-muted-foreground max-w-md mx-auto leading-relaxed">
                                    {monitoringPreviewItems.length > 0
                                      ? "Choose which rules to check."
                                      : `Set up checks from your ${thesisLabel}.`}
                                  </p>
                                  <button onClick={handleGenerateDecomposition} className="ui-label rounded-md border border-primary/40 text-primary px-5 py-2.5 hover:border-primary transition-colors">
                                    Set up monitoring checks
                                  </button>
                                </div>
                              </div>
                            )
                          )}
                          <ThesisDecompositionReview
                            key={`${decompositionEnvelope?.decomposition?.id ?? "empty"}:${decompositionEnvelope?.status ?? "none"}`}
                            envelope={decompositionEnvelope}
                            pass={latestPass}
                            events={events}
                            coverageLoading={loadingCoverage || Boolean(firstCheckThesisId && !currentFirstCheck)}
                            coverageFailed={Boolean(coverageError || currentFirstCheck?.stoppedWaiting)}
                            loading={decompositionLoading}
                            saving={decompositionSaving}
                            onGenerate={handleGenerateDecomposition}
                            onConfirm={handleConfirmDecomposition}
                          />
                        </div>

                        <aside className="space-y-5 xl:sticky xl:top-[7.5rem]">
                          <div className="product-panel p-5 sm:p-6">
                            <p className="ui-label text-muted-foreground">
                              How to review this setup
                            </p>
                            <div className="mt-3 space-y-3">
                              <div className="product-panel border border-border/60 bg-background/72 px-3 py-3">
                                <p className="font-sans text-sm leading-relaxed text-foreground/80">
                                  Keep only the checks that truly represent what has to stay true.
                                </p>
                              </div>
                              <div className="product-panel border border-border/60 bg-background/72 px-3 py-3">
                                <p className="font-sans text-sm leading-relaxed text-foreground/80">
                                  Selecting a check tells us what matters to you. It doesn’t guarantee a data source.
                                </p>
                              </div>
                              <div className="product-panel border border-border/60 bg-background/72 px-3 py-3">
                                <p className="font-sans text-sm leading-relaxed text-foreground/80">
                                  For prices and rates, look for the value and date of the last reading.
                                </p>
                              </div>
                            </div>
                          </div>

                          {activeThesis && (decompositionEnvelope?.status === "confirmed" || decompositionEnvelope?.status === "partially_confirmed") && (
                            <HistoricalAuditCard audit={currentHistoricalAudit} />
                          )}
                        </aside>
                      </div>
                    )}

                    {/* ── Log sub-tab ─────────────────────────────────────── */}
                    {thesisSubTab === "log" && (
                      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_18rem]">
                        <ConvictionLog
                          data={convictionLog}
                          loading={convictionLogLoading}
                          investorProfile={onboardingState?.investor_profile ?? null}
                        />

                        <aside className="space-y-5 xl:sticky xl:top-[7.5rem]">
                          <div className="product-panel p-5 sm:p-6">
                            <p className="ui-label text-muted-foreground">
                              Decision journal
                            </p>
                            <p className="mt-2 font-sans text-sm leading-relaxed text-foreground/80">
                              Compare your reviews across positions with the evidence that came later.
                            </p>
                            <Link href="/journal" className="mt-3 inline-block text-sm font-medium text-primary underline underline-offset-4">
                              View all decisions
                            </Link>
                          </div>

                          {invalidatedTheses.length > 0 && (
                            <div className="product-panel p-5 sm:p-6 space-y-3">
                              <p className="ui-label text-muted-foreground">
                                {onboardingState?.investor_profile === "thesis_driven" ? "Previous theses" : "Previous reasons"}
                              </p>
                              <div className="space-y-3">
                                {invalidatedTheses.map((t) => (
                                  <div key={t.id} className="product-panel border border-border/60 bg-background/72 px-4 py-3 space-y-1.5">
                                    <p className="font-sans text-sm text-foreground/85 leading-relaxed">&ldquo;{t.why_own_it}&rdquo;</p>
                                    {t.invalidation_reason && (
                                      <p className="font-sans text-xs text-muted-foreground">Closed: {t.invalidation_reason}</p>
                                    )}
                                    <p className="text-xs text-muted-foreground/60">{formatDate(t.updated_at)}</p>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}
                        </aside>
                      </div>
                    )}
                  </>
                )}

                {/* No thesis empty state */}
                {!activeThesis && !editing && (
                  <div className="grid gap-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(16rem,20rem)]">
                    <section className="product-panel overflow-hidden border border-border/70 bg-card p-5 sm:p-6">
                      <div className="space-y-5">
                        <div className="space-y-2">
                          <p className="ui-label text-primary">
                            {firstWriteGuide.eyebrow}
                          </p>
                          <div className="space-y-2">
                            <p className="type-title text-[1.6rem] leading-tight text-foreground sm:text-[1.85rem]">
                              {firstWriteGuide.title}
                            </p>
                            <p className="font-sans text-sm text-foreground/80 leading-relaxed max-w-2xl">
                              {firstWriteGuide.body}
                            </p>
                          </div>
                        </div>

                        <div className="grid gap-3 sm:grid-cols-3">
                          {firstWriteChecklist.map((item) => (
                            <div key={item.label} className="border border-border/70 bg-background/75 p-4">
                              <p className="ui-label text-muted-foreground">
                                {item.label}
                              </p>
                              <p className="mt-2 font-sans text-sm leading-relaxed text-foreground/85">
                                {item.detail}
                              </p>
                            </div>
                          ))}
                        </div>

                        <div className="flex flex-wrap items-center gap-3">
                          <button
                            onClick={() => beginEditing(true)}
                            className="bg-primary px-5 py-2.5 ui-label rounded-md text-primary-foreground transition-colors hover:bg-primary/90"
                          >
                            {firstWriteGuide.cta}
                          </button>
                          <p className="font-sans text-xs leading-relaxed text-muted-foreground">
                            {latestInvalidatedThesis
                              ? "We will preload the last version so you can rewrite from something real."
                              : "You only need a short, specific draft to unlock monitoring."}
                          </p>
                        </div>
                      </div>
                    </section>

                    <aside className="product-panel p-5 sm:p-6">
                      <p className="ui-label text-muted-foreground">
                        What this unlocks
                      </p>
                      <div className="mt-4 space-y-3">
                        {firstWriteUnlocks.map((item) => (
                          <div key={item} className="product-panel border border-border/60 bg-background/72 px-3 py-3">
                            <p className="font-sans text-sm leading-relaxed text-foreground/80">
                              {item}
                            </p>
                          </div>
                        ))}
                      </div>
                    </aside>
                  </div>
                )}

              </div>
            )}

            {/* ─── MONITORING TAB ──────────────────────────────────────── */}
            {activeTab === "monitoring" && activeThesis && (
              <ResearchQuestions questions={(convictionLog?.entries ?? [])
                .filter(entry => entry.thesis_id === activeThesis.id).flatMap(loggedQuestions)} />
            )}
            {showFirstCheck && activeThesis ? (
              <FirstEvidenceCheck
                thesis={activeThesis}
                previewItems={monitoringPreviewItems}
                pass={currentFirstCheck?.pass ?? null}
                stoppedWaiting={currentFirstCheck?.stoppedWaiting ?? false}
                finding={currentFirstCheck?.pass && !currentFirstCheck.pass.payload.error
                  ? pickFirstEvidence(events, activeThesis.id, currentFirstCheck.pass) : null}
                audit={currentHistoricalAudit}
                checksConfirmed={decompositionEnvelope?.status === "confirmed" || decompositionEnvelope?.status === "partially_confirmed"}
                preparingChecks={decompositionLoading}
                decisionPending={pendingDecisionCount > 0}
                onSetUpChecks={() => {
                  openThesisSubTab("signals");
                  if (!decompositionEnvelope?.decomposition) {
                    void generateDecompositionForThesis(activeThesis.id, { navigate: false });
                  }
                }}
                onViewChanges={openPositionChanges}
              />
            ) : activeTab === "monitoring" && (
              <div>
                <MonitoringTab
                  holdingId={holding?.id ?? null}
                  alertEventId={searchParams.get("event")}
                  hasThesis={Boolean(activeThesis)}
                  thesisId={activeThesis?.id ?? null}
                  ticker={cleanTicker(holding?.ticker ?? ticker)}
                  writtenCase={{
                    whyOwnIt: activeThesis?.why_own_it ?? "",
                    stillTrueIf: activeThesis?.must_remain_true ?? null,
                    breaksIf: activeThesis?.what_would_change_my_mind ?? null,
                  }}
                  investorProfile={onboardingState?.investor_profile ?? null}
                  pulse={pulse}
                  pass={latestPass}
                  pendingDecisionCount={pendingDecisionCount}
                  activeSignalCount={activeSignalCount}
                  hasSignals={hasSignals}
                  upcomingEarnings={upcomingEarnings}
                  decompositionLoading={decompositionLoading}
                  emptyCopy={{ title: copy.monitoringEmptyTitle, body: copy.monitoringEmptyBody, cta: copy.monitoringEmptyCta }}
                  reviewedItems={reviewedItems}
                  supportingItems={supportingItems}
                  onFlagEvent={handleFlagEvent}
                  onAfterCheckIn={handleCheckInComplete}
                  onWriteThesis={() => { beginEditing(!activeThesis); openThesisSubTab("thesis"); }}
                />
              </div>
            )}

          </motion.div>
        </AnimatePresence>
      </div>

      {/* ── Invalidate dialog ────────────────────────────────────────────── */}
      <InvalidateDialog
        open={invalidateOpen}
        onOpenChange={setInvalidateOpen}
        investorProfile={onboardingState?.investor_profile ?? null}
        reason={invalidateReason}
        onReasonChange={setInvalidateReason}
        onConfirm={handleInvalidate}
      />
    </div>
  );
}

export default function PositionDetailPage() {
  return (
    <Suspense>
      <PositionDetailInner />
    </Suspense>
  );
}

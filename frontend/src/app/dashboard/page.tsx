"use client";

import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import {
  ArrowRight,
  BellRing,
  Upload,
  CalendarClock,
} from "lucide-react";
import useSWR from "swr";
import { api, fetcher } from "@/lib/api";
import { useDashboardOverview } from "@/lib/dashboard-overview";
import { formatAssumptionLabel } from "@/lib/assumption-label";
import { buildDecisionInbox } from "@/lib/decision-inbox";
import { Allocation } from "@/components/portfolio/allocation";
import { StressTestSearch } from "@/app/_mkt/stress-test-search";
import { ResearchStart } from "@/components/research/idea-search";
import { formatCurrency, formatPercent } from "@/lib/utils";
import { OnboardingBanner } from "@/components/onboarding/onboarding-banner";
import { BehavioralMemoryStrip } from "@/components/dashboard/behavioral-memory-strip";
import { QuickAddHolding } from "@/components/portfolio/quick-add-holding";
import { SinceLastVisit } from "@/components/portfolio/since-last-visit";
import { DigestCountdown } from "@/components/portfolio/digest-countdown";
import { PositionCard, cleanTicker } from "@/components/portfolio/position-card";
import { PositionPeek } from "@/components/portfolio/position-peek";
import { AnimatedCurrency } from "@/components/ui/animated-currency";
import { AttentionCard } from "@/components/portfolio/attention-card";
import { DashboardSkeleton } from "@/components/portfolio/dashboard-skeleton";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { InfoTip } from "@/components/ui/info-tip";
import { BlindSpotsSection } from "@/components/dashboard/blind-spots-section";
import { DashboardActionCenter } from "@/components/dashboard/dashboard-action-center";
import { FollowingList } from "@/components/research/following";
import { ResearchLead, useReturningResearch } from "@/components/research/research-return";
import { deriveDashboardCoach } from "@/lib/dashboard-coach";
import { buildDashboardActionQueue, type DashboardAction } from "@/lib/dashboard-action-queue";
import { toast } from "sonner";
import type {
  DashboardCoachMemory,
  Digest,
  Holding,
  LivePrice,
  OnboardingState,
  PortfolioSummary,
  PortfolioTrend,
  Thesis,
  PortfolioPulse,
  QuarterlyReviewCurrent,
  UpcomingEarnings,
  UserPreferences,
} from "@/types";

interface RecentReviewBannerState {
  holding_id: string;
  ticker: string;
  action: "check_in" | "keep_lowered" | "invalidate" | "rewrite" | "invalidated";
  assumption_label: string | null;
  resolved_all: boolean | null;
  thesis_status: Thesis["status"];
  saved_at: string;
}

// Extracted PositionCard and AttentionCard to src/components/portfolio/


function isRecentIsoDate(value: string | null | undefined, days: number) {
  if (!value) return false;
  const ts = new Date(value).getTime();
  if (Number.isNaN(ts)) return false;
  return Date.now() - ts <= days * 24 * 60 * 60 * 1000;
}

function isRecentIsoHours(value: string | null | undefined, hours: number) {
  if (!value) return false;
  const ts = new Date(value).getTime();
  if (Number.isNaN(ts)) return false;
  return Date.now() - ts <= hours * 60 * 60 * 1000;
}

function daysUntilLabel(days: number) {
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  return `in ${days} days`;
}

function recentReviewBannerCopy(
  review: RecentReviewBannerState,
  investorProfile: "thesis_driven" | "hearsay_driven" | null,
) {
  const target = formatAssumptionLabel(review.assumption_label, investorProfile, {
    maxLength: 64,
    sentenceCaseFallback: true,
  });
  const ticker = cleanTicker(review.ticker);

  if (review.action === "invalidated" || review.thesis_status === "invalidated") {
    return {
      eyebrow: "Review saved",
      title: `${target} was marked as no longer holding for ${ticker}.`,
      body:
        investorProfile === "hearsay_driven"
          ? "That position now needs a clearer reason or an exit decision."
          : "That position now needs a clearer thesis or an exit decision.",
      href: `/dashboard/positions/${review.ticker}`,
      cta: "Rewrite →",
    };
  }

  return {
    eyebrow: "Review saved",
    title: review.assumption_label ? `${target} was reviewed for ${ticker}.` : `You reviewed ${ticker}.`,
    body: review.resolved_all == null ? "Open the position to check for any remaining reviews." : review.resolved_all
      ? "No other evidence needs a decision for this position."
      : "There’s more evidence to review for this position.",
    href: `/dashboard/positions/${review.ticker}${review.resolved_all ? "" : "?tab=monitoring"}`,
    cta: review.resolved_all ? "See position →" : "Continue review →",
  };
}

// ── Dashboard ──────────────────────────────────────────────────────────────

function DashboardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [showAddForm, setShowAddForm] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);
  const [peekHoldingId, setPeekHoldingId] = useState<string | null>(null);
  const [activationBannerDismissed, setActivationBannerDismissed] = useState(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem("dashboard_activation_banner_dismissed") === "1";
  });
  const [recentReviewBanner, setRecentReviewBanner] = useState<RecentReviewBannerState | null>(() => {
    if (typeof window === "undefined") return null;
    try {
      const raw = window.sessionStorage.getItem("dashboard_recent_review");
      if (!raw) return null;
      const parsed = JSON.parse(raw) as RecentReviewBannerState;
      if (!isRecentIsoHours(parsed.saved_at, 2)) {
        window.sessionStorage.removeItem("dashboard_recent_review");
        return null;
      }
      return parsed;
    } catch {
      return null;
    }
  });

  // SWR queries
  const { data: holdings, error: holdingsError, mutate: mutateHoldings } = useSWR<Holding[]>("/api/portfolio/holdings", fetcher);
  const { data: summary, error: summaryError, mutate: mutateSummary } = useSWR<PortfolioSummary>("/api/portfolio/summary", fetcher);
  const { data: trend = null } = useSWR<PortfolioTrend>("/api/portfolio/summary/trend", fetcher);
  const { data: currentTheses, mutate: mutateTheses } = useSWR<Thesis[]>("/api/theses/current", fetcher);
  const { data: overview, mutate: mutateOverview } = useDashboardOverview();
  const research = useReturningResearch();
  const { workspace = null, command_center: commandCenter = null, pulse, open_loops: openLoops = [] } = overview ?? {};
  const { data: coachMemory = null, mutate: mutateCoachMemory } = useSWR<DashboardCoachMemory>("/api/dashboard/coach-memory", fetcher);
  const { data: upcomingEarnings = [] } = useSWR<UpcomingEarnings[]>("/api/portfolio/upcoming-earnings", fetcher, { fallbackData: [] });
  const { data: quarterlyReview = null } = useSWR<QuarterlyReviewCurrent>("/api/quarterly-review/current", fetcher);
  const { data: digests = [], mutate: mutateDigests } = useSWR<Digest[]>("/api/digests", fetcher);
  const { data: onboardingState = null } = useSWR<OnboardingState>("/api/onboarding/state", fetcher);
  const { data: userPrefs = null } = useSWR<UserPreferences>("/api/settings", fetcher);
  const investorProfile = workspace?.investor_profile ?? onboardingState?.investor_profile ?? null;
  const displayName = userPrefs?.display_name?.trim() || null;
  const presentedCoachAdviceRef = useRef<string | null>(null);
  const [dismissedCoachAdviceKey, setDismissedCoachAdviceKey] = useState<string | null>(null);

  // Live prices (updates in background every 60s)
  const { data: livePricesRaw } = useSWR<LivePrice[]>("/api/portfolio/live-prices", fetcher, {
    refreshInterval: 60_000,
    revalidateOnFocus: true,
  });

  const livePrices = useMemo(() => {
    if (!livePricesRaw) return {};
    return Object.fromEntries(livePricesRaw.map((p) => [p.ticker, p]));
  }, [livePricesRaw]);

  const refresh = async () => {
    await Promise.all([
      mutateHoldings(),
      mutateSummary(),
      mutateTheses(),
      mutateOverview(),
      mutateCoachMemory(),
      mutateDigests(),
    ]);
  };

  // ── Derived state ─────────────────────────────────────────────────────
  const decisionInbox = useMemo(() => buildDecisionInbox({
    holdings: holdings ?? [],
    theses: currentTheses ?? [],
    pulses: pulse?.pulses ?? [],
    upcomingEarnings,
  }), [holdings, currentTheses, pulse, upcomingEarnings]);
  const thesesByHolding = decisionInbox.thesesByHoldingId;

  const hasLivePrices = Object.keys(livePrices).length > 0;
  const liveTotalValue = useMemo(() => {
    if (!holdings || !hasLivePrices) return null;
    return holdings.reduce((sum, h) => sum + (livePrices[h.ticker]?.current_value ?? h.current_value ?? h.quantity * h.average_cost_basis), 0);
  }, [holdings, livePrices, hasLivePrices]);

  const displayTotalValue = liveTotalValue ?? summary?.total_value ?? 0;
  const livePnl = liveTotalValue != null && summary ? liveTotalValue - summary.total_cost : null;
  const livePnlPct = livePnl != null && summary && summary.total_cost > 0 ? (livePnl / summary.total_cost) * 100 : null;

  const pulseByHolding = decisionInbox.pulsesByHoldingId;
  const earningsByHolding = decisionInbox.earningsByHoldingId;
  const needsAttention = decisionInbox.attentionEntries
    .map((entry) => entry.pulse)
    .filter((pulse): pulse is PortfolioPulse["pulses"][number] => Boolean(pulse));
  const missingThesisCount = decisionInbox.counts.needsWrittenCase;
  const nearTermEarnings = decisionInbox.nearTermEarnings;
  const visibleEarnings = decisionInbox.visibleEarnings;
  const coachPlan = useMemo(
    () => (workspace ? deriveDashboardCoach({ workspace, openLoops, coachMemory }) : null),
    [workspace, openLoops, coachMemory],
  );
  // A new account has no decision history yet. Only the due-date queue
  // should invite the user to start a quarterly review.
  const visibleCoachPlan = coachPlan && coachPlan.mode !== "learning"
    && coachPlan.adviceKey !== dismissedCoachAdviceKey ? coachPlan : null;
  const liveCaseCount = workspace?.summary_metrics.monitored_count ?? summary?.theses_active ?? 0;
  const atCost = holdings?.some(h => livePrices[h.ticker]?.current_value == null && h.current_value == null);
  const gain = livePnl ?? summary?.total_pnl;
  const gainPct = livePnlPct ?? summary?.total_pnl_pct;
  const latestDigest = digests[0] ?? null;
  const weeklyDigestReady = Boolean(
    latestDigest &&
    ["ready", "sent"].includes(latestDigest.status) &&
    !latestDigest.reviewed_at,
  );
  const dashboardActions = buildDashboardActionQueue({
    commandCenter,
    latestDigest,
    reviewState: { openLoops, holdings, theses: currentTheses },
    weeklyDigestReady,
    quarterlyReview,
    investorProfile,
    coachPlan: visibleCoachPlan,
  });

  // Keep the full list available when there are several gaps. A single
  // suggestion already in the task list doesn't need its own second panel.
  const blindSpots = workspace?.blind_spots ?? [];
  const singleGap = blindSpots.length === 1 ? blindSpots[0].holding.id : null;
  const gapInTasks = singleGap && dashboardActions.some(action =>
    (action.kind === "setup" && action.key.endsWith(":" + singleGap))
    || (action.coachTarget && visibleCoachPlan?.mode === "sharpen_case" && visibleCoachPlan.feedback.holdingId === singleGap),
  );
  const sortedHoldings = decisionInbox.entries.map((entry) => entry.holding);

  const recentActivation = isRecentIsoDate(onboardingState?.wizard_completed_at, 7) || isRecentIsoDate(onboardingState?.drafts_reviewed_at, 7);
  const activationSource = searchParams.get("source");
  const forcedActivationContext = activationSource === "review_drafts" || activationSource === "onboarding";
  const activatedTickers = useMemo(() => {
    if (!currentTheses) return [];
    return currentTheses
      .slice()
      .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
      .slice(0, 3)
      .map((thesis) => {
        const holding = holdings?.find((item) => item.id === thesis.holding_id);
        return holding ? cleanTicker(holding.ticker) : null;
      })
      .filter((ticker): ticker is string => Boolean(ticker));
  }, [currentTheses, holdings]);
  const showActivationBanner = (recentActivation || forcedActivationContext) && !activationBannerDismissed && (currentTheses?.length ?? 0) > 0;
  useEffect(() => {
    if (showActivationBanner) window.localStorage.setItem("dashboard_activation_banner_dismissed", "1");
  }, [showActivationBanner]);

  useEffect(() => {
    if (!visibleCoachPlan || presentedCoachAdviceRef.current === visibleCoachPlan.adviceKey) {
      return;
    }

    presentedCoachAdviceRef.current = visibleCoachPlan.adviceKey;
    void api.post("/api/dashboard/coach-feedback", {
      advice_key: visibleCoachPlan.adviceKey,
      mode: visibleCoachPlan.feedback.mode,
      event: "presented",
      holding_id: visibleCoachPlan.feedback.holdingId,
      thesis_id: visibleCoachPlan.feedback.thesisId,
      loop_key: visibleCoachPlan.feedback.loopKey,
      pattern_kind: visibleCoachPlan.feedback.patternKind,
    }).then(() => mutateCoachMemory());
  }, [visibleCoachPlan, mutateCoachMemory]);

  const recordCoachAction = async (
    event: "acted" | "skipped",
    actionLabel?: string,
  ) => {
    if (!visibleCoachPlan) return;
    await api.post("/api/dashboard/coach-feedback", {
      advice_key: visibleCoachPlan.adviceKey,
      mode: visibleCoachPlan.feedback.mode,
      event,
      holding_id: visibleCoachPlan.feedback.holdingId,
      thesis_id: visibleCoachPlan.feedback.thesisId,
      loop_key: visibleCoachPlan.feedback.loopKey,
      pattern_kind: visibleCoachPlan.feedback.patternKind,
      action_label: actionLabel ?? null,
    });
    await mutateCoachMemory();
  };

  const handleCoachAct = async (
    target: NonNullable<typeof visibleCoachPlan>["primaryCta"] | NonNullable<NonNullable<typeof visibleCoachPlan>["secondaryCta"]>,
  ) => {
    try {
      await recordCoachAction("acted", target.label);
    } catch {
      toast.error("Couldn’t save your response to this prompt.");
    } finally {
      router.push(target.href);
    }
  };

  const handleCoachSkip = async () => {
    if (!visibleCoachPlan) return;
    try {
      await recordCoachAction("skipped");
      setDismissedCoachAdviceKey(visibleCoachPlan.adviceKey);
      toast.success("Coach suggestion hidden for now.");
    } catch {
      toast.error("Couldn’t hide this prompt. Please try again.");
    }
  };

  const handleDashboardActionOpen = (action: DashboardAction) => {
    if (!action.sourceDigestId) return;
    void api.post(`/api/digests/${action.sourceDigestId}/review`)
      .then(() => mutateDigests())
      .catch(() => undefined);
  };

  const reviewedPosition = pulse?.pulses.find(item => item.holding_id === recentReviewBanner?.holding_id
    && item.ticker === recentReviewBanner?.ticker);
  const showRecentReviewBanner = Boolean(
    recentReviewBanner && reviewedPosition && isRecentIsoHours(recentReviewBanner.saved_at, 2),
  );
  const recentReviewCopy = recentReviewBanner
    ? recentReviewBannerCopy({
        ...recentReviewBanner,
        resolved_all: reviewedPosition ? reviewedPosition.unresolved_event_count === 0 : recentReviewBanner.resolved_all,
      }, investorProfile)
    : null;
  const shouldRenderOnboardingBanner = missingThesisCount === 0;

  // Loading state
  const loading = !holdings && !holdingsError;

  if (loading) {
    return <DashboardSkeleton />;
  }

  // Error state
  if (holdingsError && !holdings) {
    return (
      <div className="flex min-h-[calc(100vh-84px)] items-center justify-center px-6 py-10">
        <div className="product-panel w-full max-w-xl border border-border/70 bg-background/82 p-8 text-center">
          <div className="space-y-3">
            <p className="ui-label text-muted-foreground">
              Dashboard unavailable
            </p>
            <h1 className="type-title text-[2rem] leading-tight text-foreground">
              The portfolio did not load cleanly.
            </h1>
            <p className="mx-auto max-w-md font-sans text-sm leading-relaxed text-foreground/78">
              Try again to reload your positions.
            </p>
          </div>
          <div className="mt-6 flex justify-center">
            <button
              onClick={() => void refresh()}
              className="border border-primary/30 bg-background/72 px-4 py-2 ui-label rounded-md text-primary transition-colors hover:border-primary/55"
            >
              Retry load
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Empty state
  if (!holdings || holdings.length === 0) {
    return (
      <div className="mx-auto max-w-6xl space-y-10 px-4 py-6 sm:px-8 sm:py-10">
        {research.loading ? <p role="status">Loading saved research…</p> : research.item ? <>
          <ResearchLead item={research.item} heading="h1" />
          <div className="flex flex-wrap items-center justify-between gap-5 [--forest:#12533d] [--muted:#525f56] [--rule:#dcdace]">
            <ResearchStart><StressTestSearch showExamples={false} /></ResearchStart>
            <Link href="/connect" className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-primary hover:underline">
              Add or import holdings <ArrowRight size={16} />
            </Link>
          </div>
        </> : <header className="relative isolate rounded-2xl border border-[#deddd0] bg-[#fcf6e8] px-3 pb-[clamp(6rem,15vw,12rem)] pt-10 text-center sm:px-8 sm:pt-16">
          <div aria-hidden className="absolute inset-0 -z-10 rounded-[inherit] bg-[url('/harbour.webp')] bg-size-[100%_auto] bg-bottom bg-no-repeat [mask-image:linear-gradient(to_top,black_18%,transparent_65%)]" />
          <h1 className="type-title text-3xl sm:text-4xl">What would you like to research?</h1>
          <p className="mx-auto mb-6 mt-3 max-w-md text-pretty text-sm leading-relaxed text-muted-foreground sm:text-base">
            Look up a company or ask who benefits from a trend. You don’t need to own shares.
          </p>
          <div className="[--forest:#12533d] [--muted:#525f56] [--rule:#dcdace]">
            <ResearchStart><StressTestSearch showExamples={false} /></ResearchStart>
          </div>
          <Link href="/connect" className="mt-3 inline-flex min-h-11 items-center gap-2 text-sm font-medium text-primary hover:underline">
            Add or import holdings <ArrowRight size={16} />
          </Link>
        </header>}
        <FollowingList includeSavedIdeas featured={research.item?.idea?.id} />
      </div>
    );
  }

  const featured = overview && !openLoops.some(loop => loop.loop_type === "claim_review") &&
    !dashboardActions.some(a => a.kind === "decision") ? research.item : null;
  // ── Main dashboard ───────────────────────────────────────────────────
  return (
    <div className="mx-auto flex max-w-7xl flex-col pb-12">
      <header id="dashboard-overview" className="flex scroll-mt-24 flex-col gap-5 px-4 pt-7 sm:flex-row sm:items-center sm:justify-between sm:gap-10 sm:px-8 sm:pt-10">
        <div className="min-w-0 sm:max-w-[48%]">
          <h1 className="break-words text-sm font-medium text-muted-foreground">{displayName ? `${displayName}’s portfolio` : "Portfolio value"}</h1>
          <div className="mt-2">
            {summary || liveTotalValue != null ? (
              <AnimatedCurrency
                value={displayTotalValue}
                currency={summary?.portfolio_currency ?? holdings[0].portfolio_currency ?? "GBP"}
                className="type-figure text-[2.15rem] leading-none text-foreground sm:text-[2.65rem]"
              />
            ) : <span className="text-muted-foreground">{summaryError ? "Value unavailable" : "Loading value…"}</span>}
          </div>
          {gain != null && Number.isFinite(gain) && (
            <p className="mt-2 flex flex-wrap items-baseline gap-x-2 text-sm tabular-nums">
              <span className={`font-medium ${gain >= 0 ? "text-emerald-800" : "text-red-700"}`}>
                {gain > 0 ? "+" : ""}{formatCurrency(gain, summary?.portfolio_currency)}
                {gainPct != null && summary?.total_cost !== 0 && ` (${formatPercent(gainPct)})`}
              </span>
              <span className="text-muted-foreground">since purchase</span>
            </p>
          )}
          {atCost && <p className="mt-1 text-xs text-muted-foreground">Positions without a price use your purchase cost.</p>}
        </div>
        <Allocation holdings={holdings} prices={livePrices} total={displayTotalValue} onPeek={setPeekHoldingId} />
      </header>

      {featured && <div className="px-4 pt-6 sm:px-8"><ResearchLead item={featured} /></div>}
      {dashboardActions.length > 0 && (
        <div className="px-4 pt-6 sm:px-8">
          <DashboardActionCenter
            actions={dashboardActions}
            onCoachAct={handleCoachAct}
            onCoachSkip={handleCoachSkip}
            onActionOpen={handleDashboardActionOpen}
          />
        </div>
      )}

      {summary && (
        <div className="order-4 px-4 pt-3 sm:px-8">
          <SinceLastVisit summary={summary} trend={trend} />
        </div>
      )}

      {/* ── Banners ─────────────────────────────────────────────────── */}
      <div className="px-4 pt-3 sm:px-8 space-y-2 empty:hidden">
        {/* Only one contextual banner at a time — recent review takes priority over activation */}
        {showActivationBanner && !showRecentReviewBanner && (
          <div className="product-panel flex items-start justify-between gap-4 border border-emerald-500/20 bg-card px-5 py-4">
            <div className="space-y-1.5">
              <p className="text-sm font-medium">
                {investorProfile === "thesis_driven" ? "Thesis" : "Reason"} saved{activatedTickers.length ? ` for ${activatedTickers.join(", ")}` : ""}.
              </p>
              <p className="text-sm text-muted-foreground">Open Changes on a position to see what penKeep has checked.</p>
            </div>
            <button
              onClick={() => {
                setActivationBannerDismissed(true);
                if (typeof window !== "undefined") {
                  window.localStorage.setItem("dashboard_activation_banner_dismissed", "1");
                }
              }}
              className="text-muted-foreground hover:text-foreground text-sm leading-none transition-colors shrink-0"
              aria-label="Dismiss activation banner"
            >
              ✕
            </button>
          </div>
        )}

        {showRecentReviewBanner && recentReviewCopy && (
          <div className="product-panel flex items-start justify-between gap-4 border border-sky-500/25 bg-card px-5 py-4">
            <div className="space-y-1.5">
              <p className="ui-label text-sky-700">
                {recentReviewCopy.eyebrow}
              </p>
              <p className="font-sans text-sm leading-relaxed text-foreground/85">
                {recentReviewCopy.title}
              </p>
              <p className="font-sans text-xs leading-relaxed text-foreground/78">
                {recentReviewCopy.body}
              </p>
              <Link
                href={recentReviewCopy.href}
                className="inline-flex items-center border border-primary/25 bg-background/72 px-3 py-2 ui-label rounded-md text-primary transition-colors hover:border-primary/45"
              >
                {recentReviewCopy.cta}
              </Link>
            </div>
            <button
              onClick={() => {
                setRecentReviewBanner(null);
                if (typeof window !== "undefined") {
                  window.sessionStorage.removeItem("dashboard_recent_review");
                }
              }}
              className="text-muted-foreground hover:text-foreground text-sm leading-none transition-colors shrink-0"
              aria-label="Dismiss recent review banner"
            >
              ✕
            </button>
          </div>
        )}

        {shouldRenderOnboardingBanner && (
          <ErrorBoundary>
            <OnboardingBanner />
          </ErrorBoundary>
        )}

      </div>

      {workspace && (
        <div className="order-6 empty:hidden px-4 pt-4 sm:px-8">
          <BehavioralMemoryStrip
            workspace={workspace}
            coachMemory={coachMemory}
          />
        </div>
      )}


      <AnimatePresence>
        {!workspace && needsAttention.length > 0 && (
          <motion.div
            id="live-pressure"
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.3, delay: 0.1 }}
            className="px-4 sm:px-8 pt-5 scroll-mt-24"
          >
            <div className="product-panel p-4 sm:p-5">
              <div className="mb-4 flex items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-1.5">
                    <p className="ui-label text-muted-foreground">
                      What changed
                    </p>
                    <InfoTip label="What changed" align="center">
                      Evidence appears here only when it touches something you wrote down. Open a position to see the assumption and the model read.
                    </InfoTip>
                  </div>
                  <p className="mt-1 font-sans text-sm text-foreground/80">
                    Evidence tied to something you already wrote down.
                  </p>
                </div>
                <span className="border border-primary/20 bg-primary/6 px-2 py-1 ui-label text-primary/75">
                  {needsAttention.length} need your read
                </span>
              </div>
              <ErrorBoundary>
                <div className="flex gap-3 overflow-x-auto pb-1 scrollbar-hide">
                  {needsAttention.map((p, i) => {
                    const holding = holdings.find((h) => h.id === p.holding_id);
                    if (!holding) return null;
                    return (
                      <AttentionCard
                        key={p.holding_id}
                        holding={holding}
                        pulse={p}
                        investorProfile={investorProfile}
                        index={i}
                      />
                    );
                  })}
                </div>
              </ErrorBoundary>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Positions list ───────────────────────────────────────────── */}
      <div id="positions" className="order-1 px-4 sm:px-8 pt-6 pb-8 scroll-mt-24">
        <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_18rem] xl:grid-cols-[minmax(0,1fr)_20rem]">
        <section className="min-w-0">
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="mr-auto text-xl font-semibold tracking-tight">Positions <span className="ml-1 text-sm font-normal tabular-nums text-muted-foreground">{holdings.length}</span></h2>
            <Link href="/connect?return=dashboard" aria-label="Import holdings" className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-primary hover:underline">
              <Upload size={16} aria-hidden /> <span className="hidden min-[370px]:inline">Import</span>
            </Link>
            <button
              ref={addButton}
              onClick={() => setShowAddForm((v) => !v)}
              aria-expanded={showAddForm}
              className={`min-h-11 rounded-md border px-3 text-sm font-medium ${dashboardActions.length ? "bg-card text-primary hover:border-primary/50" : "bg-primary text-white hover:bg-primary/90"}`}
            >
              {showAddForm ? "Cancel" : "+ Add position"}
            </button>
          </div>

          <AnimatePresence>
            {showAddForm && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: "auto" }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.2 }}
                className="overflow-hidden mb-4"
              >
                <QuickAddHolding onAdd={() => { setShowAddForm(false); addButton.current?.focus(); void refresh(); }} />
              </motion.div>
            )}
          </AnimatePresence>

          <div className="product-panel overflow-hidden">
            <div aria-hidden="true" className="hidden grid-cols-[minmax(0,1fr)_9rem_5rem_11rem] gap-4 border-b px-6 py-3 text-[13px] text-muted-foreground sm:grid">
              <span>Company</span><span>Status</span><span className="text-right">Weight</span><span className="text-right">Value / Return</span>
            </div>
            <ul className="divide-y">
            {sortedHoldings.map((h) => (
              <PositionCard
                key={h.id}
                holding={h}
                thesis={thesesByHolding[h.id]}
                pulse={pulseByHolding[h.id]}
                earnings={earningsByHolding[h.id]}
                livePrice={livePrices[h.ticker]}
                totalValue={displayTotalValue}
                onPeek={() => setPeekHoldingId(h.id)}
                investorProfile={investorProfile}
              />
            ))}
            </ul>
          </div>
        </section>

        <aside className="self-start space-y-5 lg:sticky lg:top-[96px]">
          <div className="product-panel p-4 sm:p-5">
            <h2 className="font-semibold">At a glance</h2>
            <p className="mt-2 text-sm text-muted-foreground">
              {workspace || summary ? `Monitoring ${liveCaseCount} of ${holdings.length} position${holdings.length === 1 ? "" : "s"}` : "Monitoring status unavailable"}
            </p>
            {summary?.fx_unavailable && (
              <div className="mt-3 border border-amber-500/20 bg-amber-500/6 px-3 py-2.5">
                <p className="ui-label text-amber-800">
                  FX unavailable
                </p>
                <p className="mt-1 font-sans text-xs leading-relaxed text-foreground/78">
                  {summary.preferred_currency} conversion is temporarily unavailable. Values are shown in GBP.
                </p>
              </div>
            )}

            <div className="mt-5 space-y-3 border-t border-border/60 pt-4">
              <div className="flex items-start gap-3">
                <CalendarClock className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                <p className="font-sans text-sm leading-relaxed text-foreground/85">
                  {nearTermEarnings
                    ? `${cleanTicker(nearTermEarnings.ticker)} reports ${daysUntilLabel(nearTermEarnings.days_until)}.`
                    : "No earnings reports in the next three weeks."}
                </p>
              </div>

              {pulse?.next_digest_at && (
                <div className="flex items-start gap-3 border-t border-border/60 pt-3">
                  <BellRing className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                  <div className="space-y-1">
                    <p className="ui-label text-muted-foreground">
                      Next digest
                    </p>
                    <DigestCountdown nextDigestAt={pulse.next_digest_at} />
                  </div>
                </div>
              )}
            </div>

            <Link href="/dashboard/simulate" className="mt-5 flex items-center justify-between border-t pt-4 text-sm font-medium text-primary hover:underline">
              Simulate a trade <ArrowRight size={16} />
            </Link>
          </div>

          {!gapInTasks && (
            <BlindSpotsSection blindSpots={blindSpots} investorProfile={investorProfile} />
          )}
        </aside>
        </div>
      </div>

      <div className="order-2 px-4 sm:px-8 empty:hidden"><FollowingList featured={featured?.idea?.id} /></div>

      {/* ── Position peek (slide-over) ───────────────────────────────── */}
      {(() => {
        const peeked = peekHoldingId ? holdings.find((h) => h.id === peekHoldingId) ?? null : null;
        return (
          <PositionPeek
            holding={peeked}
            thesis={peeked ? thesesByHolding[peeked.id] : undefined}
            pulse={peeked ? pulseByHolding[peeked.id] : undefined}
            earnings={peeked ? earningsByHolding[peeked.id] : undefined}
            livePrice={peeked ? livePrices[peeked.ticker] : undefined}
            totalValue={displayTotalValue}
            investorProfile={investorProfile}
            onClose={() => setPeekHoldingId(null)}
          />
        );
      })()}

      {/* ── Footer strip ─────────────────────────────────────────────── */}
      {(visibleEarnings.length > 0) && (
        <ErrorBoundary>
          <div className="order-5 px-4 sm:px-8">
            <div className="product-panel mb-2 px-4 py-3 sm:px-5">
              <div className="flex flex-wrap items-center gap-3 overflow-x-auto">
                <p className="shrink-0 ui-label text-muted-foreground">
                  Upcoming earnings
                </p>
                <div className="flex items-center gap-2">
                  {visibleEarnings.slice(0, 6).map((e) => (
                    <Link
                      key={e.holding_id}
                      href={`/dashboard/positions/${e.ticker}`}
                      className="group flex items-center gap-2 shrink-0 border border-border/70 bg-background/72 px-2.5 py-1.5 transition-colors hover:border-foreground/20"
                    >
                      <span className="text-xs font-medium text-primary/70 transition-colors group-hover:text-primary">
                        {cleanTicker(e.ticker)}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {e.days_until === 0 ? "today" : e.days_until === 1 ? "tomorrow" : `${e.days_until}d`}
                      </span>
                    </Link>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </ErrorBoundary>
      )}
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense>
      <DashboardInner />
    </Suspense>
  );
}

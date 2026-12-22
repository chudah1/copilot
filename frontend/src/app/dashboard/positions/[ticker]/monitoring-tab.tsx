"use client";

import { HeldUpThisWeek } from "@/components/monitoring/held-up-this-week";
import { ReviewedThisWeek } from "@/components/monitoring/reviewed-this-week";
import { ThesisCheckIn } from "@/components/thesis/thesis-check-in";
import { InfoTip } from "@/components/ui/info-tip";
import { AlertEvidence, originalAlertClaim } from "@/components/monitoring/alert-evidence";
import useSWR from "swr";
import { fetcher } from "@/lib/api";
import type {
  MonitoringEvent,
  HoldingPulse,
  UpcomingEarnings,
  ReviewedItem,
  SubmitClaimReviewsResponse,
  SupportingItem,
  ThesisCheckIn as ThesisCheckInData,
} from "@/types";

interface MonitoringTabProps {
  holdingId: string | null;
  alertEventId: string | null;
  hasThesis: boolean;
  thesisId: string | null;
  ticker: string;
  writtenCase: {
    whyOwnIt: string;
    stillTrueIf: string | null;
    breaksIf: string | null;
  };
  investorProfile: "thesis_driven" | "hearsay_driven" | null;
  pulse: HoldingPulse | null;
  pendingDecisionCount: number;
  activeSignalCount: number;
  hasSignals: boolean;
  upcomingEarnings: UpcomingEarnings | null;
  decompositionLoading: boolean;
  emptyCopy: { title: string; body: string; cta: string };
  reviewedItems: ReviewedItem[];
  supportingItems: SupportingItem[];
  onFlagEvent: (eventId: string) => Promise<void>;
  onAfterCheckIn: (
    result: SubmitClaimReviewsResponse,
    thesisAction: "keep_lowered" | "rewrite" | "invalidate" | null,
  ) => Promise<void> | void;
  onWriteThesis: () => void;
}

export function MonitoringTab({
  holdingId,
  alertEventId,
  hasThesis,
  thesisId,
  ticker,
  writtenCase,
  investorProfile,
  pulse,
  pendingDecisionCount,
  activeSignalCount,
  hasSignals,
  upcomingEarnings,
  decompositionLoading,
  emptyCopy,
  reviewedItems,
  supportingItems,
  onFlagEvent,
  onAfterCheckIn,
  onWriteThesis,
}: MonitoringTabProps) {
  const { data: alertEvent, error: alertError, isLoading: alertLoading, mutate: refreshAlert } = useSWR<MonitoringEvent>(
    alertEventId && holdingId ? `/api/monitoring/events/${encodeURIComponent(alertEventId)}` : null,
    fetcher,
    { shouldRetryOnError: false },
  );
  const { data: alertCheckIn, error: checkInError } = useSWR<ThesisCheckInData>(
    alertEventId && thesisId ? `/api/theses/${thesisId}/check-in` : null,
    fetcher,
  );
  const selectedEvent = alertEvent?.holding_id === holdingId ? alertEvent : null;
  const waitingForCheckIn = Boolean(alertEventId && thesisId && !alertCheckIn && !checkInError);
  const targetPending = Boolean(selectedEvent && !selectedEvent.review_action && selectedEvent.thesis_id === thesisId &&
    alertCheckIn?.claims.some((claim) => claim.needs_review && claim.threatens.some((item) => item.id === selectedEvent.id)));
  const alertContext = alertEventId ? (
    alertLoading || waitingForCheckIn ? <p className="text-sm text-muted-foreground">Finding the evidence from your alert…</p>
      : alertError || !selectedEvent ? <p className="product-panel p-4 text-sm text-muted-foreground">This evidence is no longer available for this position.</p>
        : targetPending ? null : <AlertEvidence event={selectedEvent} />
  ) : null;
  if (!hasThesis) {
    return (
      <div className="space-y-4">
      {alertContext}
      <section className="product-panel border border-border/70 bg-card p-5 sm:p-6">
        <p className="ui-label text-primary">
          Set up monitoring
        </p>
        <h2 className="mt-2 type-title text-[1.6rem] leading-tight text-foreground sm:text-[1.85rem]">
          {emptyCopy.title}
        </h2>
        <p className="mt-2 max-w-2xl font-sans text-sm leading-relaxed text-foreground/80">
          {emptyCopy.body}
        </p>
        <button
          onClick={onWriteThesis}
          className="mt-5 bg-primary px-5 py-2.5 ui-label rounded-md text-primary-foreground transition-colors hover:bg-primary/90"
        >
          {emptyCopy.cta}
        </button>
      </section>
      </div>
    );
  }

  const noDecisionPending = alertCheckIn ? alertCheckIn.needs_review_count === 0 : pendingDecisionCount === 0;
  const watchSummary = pulse?.pulse_basis === "evidence" && pulse.pulse_status === "watch"
    ? pulse.latest_event_summary || pulse.assumption_label || pulse.reason : null;
  const earningsDays = upcomingEarnings?.days_until;
  const monitoringStatus = decompositionLoading
    ? "Updating your checks…"
    : hasSignals && activeSignalCount > 0
      ? `${activeSignalCount} active check${activeSignalCount === 1 ? "" : "s"}`
      : "Confirm the suggested checks in the Checks tab to finish setup.";

  return (
    <div className="space-y-8">
      {alertContext}
      {noDecisionPending && <section className="product-panel border border-border/70 bg-card p-5 sm:p-6">
        <div className="flex items-center gap-1.5">
          <p className="ui-label text-primary">
            What changed
          </p>
          <InfoTip label="What changed">
            {investorProfile === "thesis_driven"
              ? "This page shows evidence that supports or challenges something in your thesis. Reviewed items move to the review trail."
              : investorProfile === "hearsay_driven"
                ? "This page shows evidence that supports or challenges something in your reason. Reviewed items move to the review trail."
                : "This page shows evidence that supports or challenges something in your reason. Reviewed items move to the review trail."}
          </InfoTip>
        </div>
        <h2 className="mt-2 type-title text-[1.6rem] leading-tight text-foreground sm:text-[1.85rem]">
          {watchSummary ? "Worth a look" : !pulse ? "Check status unavailable" :
            pulse.coverage_status === "unavailable" ? "We couldn’t complete the latest check." :
            pulse.coverage_status === "partial" ? "Some sources were unavailable." :
            !pulse.last_checked_at ? "Waiting for the first check" : "Nothing new needs your decision."}
        </h2>
        {!watchSummary && pulse?.coverage_status === "unavailable" && (
          <p className="mt-3 text-sm">Try again later using Check now under More.</p>
        )}
        {!watchSummary && pulse?.coverage_status === "partial" && (
          <p className="mt-3 text-sm">We found nothing that needs a decision in the sources we could check.</p>
        )}
        {watchSummary && <p className="mt-3 max-w-2xl text-sm leading-relaxed">
          {watchSummary} <span className="text-muted-foreground">No decision needed yet.</span>
        </p>}
        <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
          {monitoringStatus}
          {earningsDays != null && earningsDays >= 0 && earningsDays <= 30 && (
            <span className="ml-2">Earnings {earningsDays === 0 ? "today" : earningsDays === 1 ? "tomorrow" : `in ${earningsDays} days`}.</span>
          )}
        </p>
      </section>}

      {!noDecisionPending && thesisId && !alertLoading && !waitingForCheckIn && (
        <ThesisCheckIn
          key={`${thesisId}:${alertEventId ?? ""}`}
          thesisId={thesisId}
          ticker={ticker}
          investorProfile={investorProfile}
          writtenCase={writtenCase}
          focusEventId={targetPending ? alertEventId : null}
          focusOriginalClaim={targetPending ? originalAlertClaim(selectedEvent?.evidence_summary ?? null) : null}
          onFlagEvent={async (eventId) => {
            await onFlagEvent(eventId);
            if (eventId === alertEventId) await refreshAlert();
          }}
          onAfterSubmit={async (result, action) => {
            await onAfterCheckIn(result, action);
            if (alertEventId) await refreshAlert();
          }}
          presentation="guided"
        />
      )}

      {/* While a check-in is open, supporting evidence already renders inside
          each claim card — repeating it here showed the same items twice. */}
      {noDecisionPending && supportingItems.length > 0 && (
        <HeldUpThisWeek items={supportingItems} />
      )}

      {noDecisionPending && reviewedItems.length > 0 && (
        <ReviewedThisWeek items={reviewedItems} />
      )}

    </div>
  );
}

"use client";

import Link from "next/link";
import { formatAssumptionLabel } from "@/lib/assumption-label";
import { tightenInvestorCopy } from "@/lib/investor-language";
import { pendingRewrite, weightLabel } from "@/lib/portfolio-overview";
import { positionBlindSpotHref, positionDetailHref, positionMonitoringHref, positionThesisEditorHref } from "@/lib/position-links";
import { formatCurrency, formatDate, formatPercent } from "@/lib/utils";
import { getDecisionState } from "@/lib/decision-state";
import type { Holding, Thesis, HoldingPulse, LivePrice, UpcomingEarnings } from "@/types";
export function cardStatusCopy(args: {
  hasThesis: boolean;
  pulse?: HoldingPulse;
  thesis?: Thesis;
  investorProfile?: "thesis_driven" | "hearsay_driven" | null;
}) {
  const { hasThesis, pulse, thesis, investorProfile } = args;
  const noun = investorProfile === "thesis_driven" ? "thesis" : "reason";
  const assumptionLabel = formatAssumptionLabel(pulse?.assumption_label, investorProfile, {
    maxLength: 54,
    sentenceCaseFallback: true,
  });
  const pulseReason = pulse?.reason
    ? tightenInvestorCopy(pulse.reason, investorProfile)
    : null;
  const decisionState = getDecisionState({ thesis, pulse });
  if (decisionState.kind === "needs_written_case" || !hasThesis) {
    return {
      eyebrow: `No ${noun} yet`,
      headline: "Why did you buy this investment?",
      detail: "Write down what you expect to happen and what would make you reconsider.",
      tone: "text-muted-foreground",
    };
  }

  if (pendingRewrite(pulse)) {
    return {
      eyebrow: `Review your ${noun}`,
      headline: `Does your ${noun} still reflect why you own this position?`,
      detail: "",
      tone: "text-muted-foreground",
    };
  }

  if (decisionState.kind === "needs_decision") {
    return {
      eyebrow: "Needs decision",
      headline: `${assumptionLabel} needs a decision.`,
      detail: pulseReason || "Something meaningful changed.",
      tone: "text-red-600",
    };
  }

  if (decisionState.kind === "changed") {
    return {
      eyebrow: "Changed",
      headline: `${assumptionLabel} is being tested.`,
      detail: pulseReason || "Review the latest evidence.",
      tone: "text-amber-700",
    };
  }

  if (pulse?.pulse_basis === "case_review") {
    return {
      eyebrow: "Refresh due",
      headline: `Does your ${noun} still hold?`,
      detail: "Check what you wrote against what you know today.",
      tone: "text-muted-foreground",
    };
  }

  if (pulse?.coverage_status === "partial" || pulse?.coverage_status === "unavailable") {
    const partial = pulse.coverage_status === "partial";
    return {
      eyebrow: partial ? "Partial check" : "Check unavailable",
      headline: partial ? "Some sources were unavailable." : "We couldn’t complete the latest check.",
      detail: "",
      tone: "text-muted-foreground",
    };
  }

  if (!pulse?.last_checked_at) {
    return {
      eyebrow: pulse ? "Awaiting first check" : "Check status unavailable",
      headline: pulse ? `Your ${noun} is saved.` : "We don’t have a recent check for this position.",
      detail: pulse ? "Open the position to check for new evidence." : "",
      tone: "text-muted-foreground",
    };
  }

  return {
    eyebrow: "No decision needed",
    headline: `Last checked ${formatDate(pulse.last_checked_at)}`,
    detail: "",
    tone: "text-primary",
  };
}

export function cleanTicker(ticker: string) {
  return ticker.replace(/_US_EQ$/, "").replace(/_EQ$/, "");
}

interface PositionCardProps {
  holding: Holding;
  thesis?: Thesis;
  pulse?: HoldingPulse;
  earnings?: UpcomingEarnings;
  livePrice?: LivePrice;
  totalValue: number;
  /** When set, a plain left-click peeks instead of navigating. Modifier
      clicks and middle-clicks keep native link behavior (new tab, etc.). */
  onPeek?: () => void;
  investorProfile?: "thesis_driven" | "hearsay_driven" | null;
}

export function PositionCard({
  holding,
  thesis,
  pulse,
  earnings,
  livePrice,
  totalValue,
  onPeek,
  investorProfile,
}: PositionCardProps) {
  const cost = holding.quantity * holding.average_cost_basis;
  const quote = livePrice?.current_value ?? holding.current_value;
  const value = quote ?? cost;
  const pnl = value - cost;
  const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0;
  const allocationPct = totalValue > 0
    ? Math.min(100, Math.max(0, (value / totalValue) * 100))
    : 0;

  const decision = getDecisionState({ thesis, pulse });
  const hasThesis = decision.kind !== "needs_written_case";
  const needsReview = decision.kind === "needs_decision" || decision.kind === "changed";
  const currency = holding.portfolio_currency ?? "GBP";
  const status = cardStatusCopy({ hasThesis, pulse, thesis, investorProfile });

  return (
    <li className="group relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-muted/60 focus-within:bg-muted/60 sm:py-5 sm:grid-cols-[minmax(0,1fr)_9rem_5rem_11rem] sm:px-6">
      <div className="min-w-0">
        <Link
          href={positionDetailHref(holding.ticker)}
          aria-haspopup={onPeek ? "dialog" : undefined}
          className="break-words font-semibold after:absolute after:inset-0 group-hover:text-primary"
          onClick={(e) => {
            if (!onPeek || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
            e.preventDefault();
            onPeek();
          }}
        >
          {cleanTicker(holding.ticker)}
        </Link>
        <p className="truncate text-sm text-muted-foreground">{holding.name}</p>
      </div>
      <div className="text-right tabular-nums [overflow-wrap:anywhere] sm:col-start-4 sm:row-start-1">
        <p className="font-medium">{formatCurrency(value, currency)}</p>
        <p className={`text-[13px] ${pnl >= 0 ? "text-emerald-800" : "text-red-700"}`}>
          {livePrice?.fx_unavailable && livePrice.current_value == null ? (
            <span className="text-muted-foreground">{quote == null ? "At cost" : "Last saved"} · FX unavailable</span>
          ) : quote == null ? (
            <span className="text-muted-foreground">At cost · no price</span>
          ) : <>{pnl > 0 ? "+" : ""}{formatCurrency(pnl, currency)}{cost > 0 && ` (${formatPercent(pnlPct)})`}</>}
        </p>
      </div>
      <div className="text-[13px] sm:col-start-2 sm:row-start-1">
        {!hasThesis ? (
          <Link className="relative inline-flex min-h-10 items-center font-medium text-primary underline underline-offset-4"
            href={positionBlindSpotHref(holding.ticker)}>
            {investorProfile === "thesis_driven" ? "Write thesis" : "Add reason"}
          </Link>
        ) : pendingRewrite(pulse) ? (
          <Link href={positionThesisEditorHref(holding.ticker)} className="relative inline-flex min-h-10 items-center font-medium text-primary underline underline-offset-4">
            {status.eyebrow}
          </Link>
        ) : needsReview ? (
          <Link href={positionMonitoringHref(holding.ticker)}
            className={`relative inline-flex min-h-10 items-center font-medium underline underline-offset-4 ${decision.kind === "needs_decision" ? "text-red-700" : "text-amber-800"}`}>
            {decision.kind === "needs_decision" ? "Review evidence" : "See what changed"}
          </Link>
        ) : (
          <span className="text-muted-foreground">
            {status.eyebrow}
          </span>
        )}
        {earnings && earnings.days_until <= 5 && (
          <p className="text-muted-foreground">
            Earnings {earnings.days_until === 0 ? "today" : earnings.days_until === 1 ? "tomorrow" : `in ${earnings.days_until}d`}
          </p>
        )}
      </div>
      <p className="text-right text-[13px] tabular-nums text-muted-foreground sm:col-start-3 sm:row-start-1">
        {totalValue > 0 ? <>{weightLabel(allocationPct)} <span className="sm:sr-only">of portfolio</span></> : "—"}
      </p>
    </li>
  );
}

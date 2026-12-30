"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { formatCurrency } from "@/lib/utils";
import { CheckNowButton } from "@/components/monitoring/check-now-button";
import type { CheckNowResponse, Holding, HoldingPulse, Thesis } from "@/types";
import { WatchReceipt } from "@/components/portfolio/watch-receipt";
import { PriceSparkline } from "@/components/portfolio/price-sparkline";
import { ageInDays, getDecisionState } from "@/lib/decision-state";
import type { CaseReviewPressure } from "@/lib/decision-state";
import { cleanTicker } from "./position-helpers";

export type PositionSectionId = "reason" | "changes" | "checks" | "history";

interface PositionHeaderProps {
  holding: Holding;
  activeThesis: Thesis | undefined;
  pulse: HoldingPulse | null;
  investorProfile: "thesis_driven" | "hearsay_driven" | null;
  hasPrice: boolean;
  value: number;
  pnl: number;
  pnlPct: string;
  stalePressure: CaseReviewPressure | null;
  sections: { id: PositionSectionId; label: string; badge?: number | string }[];
  activeSection: PositionSectionId;
  compactForReview: boolean;
  pendingDecisionCount: number;
  deleteConfirming: boolean;
  deleteLoading: boolean;
  onDelete: () => void;
  onSetDeleteConfirming: (v: boolean) => void;
  onCheckNowComplete: (result: CheckNowResponse) => Promise<void> | void;
  onSelectSection: (id: PositionSectionId) => void;
  onOpenNote: () => void;
}

export function PositionHeader({
  holding, activeThesis, pulse, investorProfile, hasPrice, value, pnl, pnlPct,
  stalePressure, sections, activeSection, compactForReview, pendingDecisionCount, deleteConfirming,
  deleteLoading, onDelete, onSetDeleteConfirming, onCheckNowComplete, onSelectSection,
  onOpenNote,
}: PositionHeaderProps) {
  const decisionState = getDecisionState({ thesis: activeThesis, pulse });
  const checked = pulse?.last_checked_at && (!pulse.coverage_status || pulse.coverage_status === "complete");
  const daysSinceUpdate = activeThesis ? ageInDays(activeThesis.updated_at) : null;
  // Native price vs native average cost — same currency, so FX noise drops out.
  const priceVsAvgCostPct =
    holding.current_price != null &&
    holding.average_cost_native != null &&
    holding.average_cost_native > 0
      ? ((holding.current_price - holding.average_cost_native) / holding.average_cost_native) * 100
      : null;
  const decisionStatusDot = {
    needs_written_case: "bg-border",
    needs_decision: "bg-red-500",
    changed: "bg-amber-500",
    calm: "bg-emerald-500",
  }[decisionState.kind];

  return (
    <>
      <div className="relative z-20 border-b border-border/60 bg-background">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-10">

          {/* Nav row */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-4 pb-5">
            <Link
              href="/dashboard"
              className="ui-label text-muted-foreground hover:text-primary transition-colors"
            >
              ← Portfolio
            </Link>
            <div className="flex flex-wrap items-center gap-2">
              {pendingDecisionCount > 0 && activeSection !== "changes" && (
                <button
                  onClick={() => onSelectSection("changes")}
                  className="bg-primary px-3 py-2 ui-label rounded-md text-primary-foreground transition-colors hover:bg-primary/90"
                >
                  Review changes
                </button>
              )}
              <button
                onClick={onOpenNote}
                className="rounded-md border bg-card px-3 py-2.5 ui-label text-primary transition-colors hover:border-primary/40"
              >
                + Note
              </button>
              <details className="group relative">
                <summary className="cursor-pointer list-none rounded-md border bg-card px-3 py-2.5 ui-label text-muted-foreground transition-colors hover:border-border hover:text-foreground">
                  More
                </summary>
                <div className="absolute right-0 top-[calc(100%+0.4rem)] z-50 w-56 space-y-2 rounded-lg border bg-card p-3 shadow-xl">
                  <CheckNowButton
                    key={JSON.stringify([
                      holding.id, activeThesis?.id, activeThesis?.thesis_kind, activeThesis?.why_own_it,
                      activeThesis?.must_remain_true, activeThesis?.what_would_change_my_mind,
                      activeThesis?.interpretation, activeThesis?.ai_summary,
                    ])}
                    holdingId={holding.id}
                    savedAt={activeThesis?.case_changed_at ?? activeThesis?.updated_at}
                    ticker={holding.ticker}
                    currency={holding.currency}
                    portfolioCurrency={holding.portfolio_currency ?? "GBP"}
                    onComplete={onCheckNowComplete}
                  />
                  {deleteConfirming ? (
                    <div className="space-y-2 border border-red-500/20 bg-red-500/5 p-2.5">
                      <p className="font-sans text-xs leading-relaxed text-red-700/80">Remove this position and its history?</p>
                      <div className="flex gap-2">
                        <button
                          onClick={onDelete}
                          disabled={deleteLoading}
                          className="border border-red-500/25 bg-background/80 px-2.5 py-1.5 ui-label text-red-700/80 disabled:opacity-40"
                        >
                          {deleteLoading ? "Removing…" : "Remove"}
                        </button>
                        <button
                          onClick={() => onSetDeleteConfirming(false)}
                          className="border border-border/60 bg-background/72 px-2.5 py-1.5 ui-label text-muted-foreground"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      onClick={() => onSetDeleteConfirming(true)}
                      className="w-full border border-border/60 bg-background/72 px-3 py-2 text-left ui-label text-muted-foreground transition-colors hover:border-red-500/30 hover:text-red-700"
                    >
                      Remove position
                    </button>
                  )}
                </div>
              </details>
            </div>
          </div>

          {/* Identity + value row */}
          <div className="flex flex-wrap justify-between gap-4 pb-5">
            <div>
              <h1 className="type-title text-3xl sm:text-4xl">
                {cleanTicker(holding.ticker)}
              </h1>
              {holding.name && holding.name !== holding.ticker && (
                <p className="font-sans text-[13px] text-muted-foreground mt-1 leading-none">
                  {holding.name}
                </p>
              )}
            </div>
            <div className="min-w-0 flex-1 text-right [overflow-wrap:anywhere]">
              <p className="ui-label text-muted-foreground">
                Value
              </p>
              {hasPrice ? (
                <>
                  <p className="type-figure text-xl sm:text-2xl tabular-nums text-foreground leading-tight">
                    {formatCurrency(value, holding.portfolio_currency ?? "GBP")}
                  </p>
                  <p className={`text-sm tabular-nums mt-0.5 ${pnl >= 0 ? "text-emerald-700" : "text-red-600"}`}>
                    {pnl >= 0 ? "+" : ""}{formatCurrency(pnl, holding.portfolio_currency ?? "GBP")}
                    <span className="opacity-60 ml-1.5">({pnl >= 0 ? "+" : ""}{pnlPct}%)</span>
                  </p>
                </>
              ) : (
                <>
                  <p className="type-figure text-xl sm:text-2xl tabular-nums text-muted-foreground/70 leading-tight">—</p>
                  <p className="ui-label text-muted-foreground mt-1">
                    Price unavailable
                  </p>
                </>
              )}
              <WatchReceipt
                pulse={pulse ?? undefined}
                hasThesis={Boolean(activeThesis)}
                className="mt-1"
              />
            </div>
          </div>

          {!compactForReview && (
            <>
              <div className="mb-4 grid grid-cols-3 gap-2 border-y py-4 [overflow-wrap:anywhere]">
                <div className="min-w-0">
                  <p className="ui-label text-muted-foreground">
                    Shares
                  </p>
                  <p className="mt-1 font-medium text-sm tabular-nums text-foreground">
                    {holding.quantity.toLocaleString()}
                  </p>
                </div>
                <div className="min-w-0">
                  <p className="ui-label text-muted-foreground">
                    Current price
                  </p>
                  <p className="mt-1 font-medium text-sm tabular-nums text-foreground">
                    {holding.current_price != null
                      ? formatCurrency(holding.current_price, holding.currency || "GBP")
                      : "—"}
                  </p>
                </div>
                <div className="min-w-0">
                  <p className="ui-label text-muted-foreground">
                    Average cost
                  </p>
                  <p className="mt-1 font-medium text-sm tabular-nums text-foreground">
                    {holding.average_cost_native != null
                      ? formatCurrency(holding.average_cost_native, holding.currency || "GBP")
                      : formatCurrency(
                          holding.average_cost_basis,
                          holding.portfolio_currency ?? "GBP",
                        )}
                  </p>
                  {priceVsAvgCostPct != null && (
                    <p className={`mt-0.5 font-sans text-[10px] leading-tight ${priceVsAvgCostPct >= 0 ? "text-emerald-700" : "text-red-600"}`}>
                      Price is {Math.abs(priceVsAvgCostPct).toFixed(1)}% {priceVsAvgCostPct >= 0 ? "above" : "below"} this
                    </p>
                  )}
                </div>
              </div>

              <div>
                <PriceSparkline
                  holdingId={holding.id}
                  className="mb-3"
                  investorProfile={investorProfile}
                />
              </div>
            </>
          )}

          {/* The Changes tab already describes the current review. */}
          {activeSection !== "changes" && <div className="flex flex-wrap items-center gap-4 pb-4">
            {(!activeThesis || checked || decisionState.kind !== "calm") && <div className="flex flex-wrap items-center gap-2">
              <span className={`h-1.5 w-1.5 rounded-full ${decisionStatusDot}`} />
              <span className="ui-label text-muted-foreground">
                {decisionState.kind === "calm" ? "No decision needed" : decisionState.label}
              </span>
            </div>}
            {activeThesis && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-muted-foreground">
                  Updated {daysSinceUpdate === 0 ? "today" : `${daysSinceUpdate}d ago`}
                </span>
                {stalePressure && (
                  <>
                    <span className="text-border text-[10px]">·</span>
                    <span className="text-xs text-amber-700/80">
                      Review cadence {stalePressure.cadenceDays}d
                    </span>
                  </>
                )}
              </div>
            )}
          </div>}

        </div>
      </div>

      {/* Keep only the lightweight tab rail sticky; the hero above keeps its
          natural height so scrolling never causes a layout jump. */}
      <div className="sticky top-16 sm:top-[72px] z-30 border-b border-border/60 bg-background/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-5xl items-center gap-4 px-4 sm:px-6 lg:px-10">
          <span className="hidden shrink-0 border-r border-border/60 py-3 pr-4 ui-label text-muted-foreground sm:inline">
            {cleanTicker(holding.ticker)}
          </span>
          <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
            {sections.map((section) => (
              <button
                key={section.id}
                onClick={() => onSelectSection(section.id)}
                aria-pressed={activeSection === section.id}
                className="relative py-3 px-2 sm:px-4 ui-label transition-colors flex items-center gap-2 whitespace-nowrap"
                style={{ color: activeSection === section.id ? "var(--primary)" : "var(--muted-foreground)" }}
              >
                {section.label}
                {section.badge !== undefined && section.badge !== 0 && (
                  <span className={`inline-flex items-center justify-center h-4 min-w-4 px-1 rounded-sm text-xs tabular-nums ${
                    section.id === "changes" && pendingDecisionCount > 0
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground/60"
                  }`}>
                    {section.badge}
                  </span>
                )}
                {activeSection === section.id && (
                  <motion.div
                    layoutId="position-section-indicator"
                    className="absolute bottom-0 left-0 right-0 h-0.5 bg-primary"
                    transition={{ type: "spring", stiffness: 400, damping: 35 }}
                  />
                )}
              </button>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}

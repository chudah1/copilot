"use client";

import { Dialog } from "@base-ui/react/dialog";
import { X } from "lucide-react";
import Link from "next/link";
import { pendingRewrite, weightLabel } from "@/lib/portfolio-overview";
import { positionBlindSpotHref, positionDetailHref, positionMonitoringHref } from "@/lib/position-links";
import { formatCurrency, formatPercent, formatDate } from "@/lib/utils";
import { getDecisionState } from "@/lib/decision-state";
import { AnimatedCurrency } from "@/components/ui/animated-currency";
import { PriceSparkline } from "./price-sparkline";
import { cardStatusCopy, cleanTicker } from "./position-card";
import type { Holding, Thesis, HoldingPulse, LivePrice, UpcomingEarnings } from "@/types";

interface PositionPeekProps {
  holding: Holding | null;
  thesis?: Thesis;
  pulse?: HoldingPulse;
  earnings?: UpcomingEarnings;
  livePrice?: LivePrice;
  totalValue: number;
  investorProfile?: "thesis_driven" | "hearsay_driven" | null;
  onClose: () => void;
}

/**
 * Slide-over peek at a position from the dashboard — everything already
 * loaded on the page, no navigation, no extra fetches. The full position
 * page stays one click away.
 */
export function PositionPeek(props: PositionPeekProps) {
  const { holding, onClose } = props;
  return (
    <Dialog.Root open={!!holding} onOpenChange={open => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-[60] bg-foreground/25 backdrop-blur-[2px] motion-safe:transition-opacity data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
        <Dialog.Popup className="fixed inset-y-0 right-0 z-[61] flex w-full max-w-[27rem] flex-col border-l bg-card shadow-xl outline-none motion-safe:data-[open]:transition-transform motion-safe:data-[open]:duration-200 data-[starting-style]:translate-x-full">
          {holding && <PeekContent {...props} holding={holding} />}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function PeekContent({
  holding, thesis, pulse, earnings, livePrice, totalValue, investorProfile,
}: PositionPeekProps & { holding: Holding }) {
  const cost = holding.quantity * holding.average_cost_basis;
  const quote = livePrice?.current_value ?? holding.current_value;
  const value = quote ?? cost;
  const pnl = value - cost;
  const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0;
  const allocationPct = totalValue > 0
    ? Math.min(100, Math.max(0, (value / totalValue) * 100))
    : 0;
  const currency = holding.portfolio_currency ?? "GBP";
  const hasThesis = Boolean(thesis?.why_own_it.trim());
  const decisionState = getDecisionState({ thesis, pulse });
  const statusCopy = cardStatusCopy({ hasThesis, pulse, thesis, investorProfile });
  const hasLivePulse = !pendingRewrite(pulse) && (decisionState.kind === "changed" || decisionState.kind === "needs_decision");
  const positionHref = positionDetailHref(holding.ticker);
  const writtenNoun = investorProfile === "thesis_driven" ? "thesis" : "reason";

  return (
    <>
      {/* Header */}
      <div className="flex items-start justify-between gap-4 border-b border-border/60 px-5 py-4">
        <div className="min-w-0">
          <Dialog.Title className="text-2xl font-semibold tracking-tight">
            {cleanTicker(holding.ticker)}
          </Dialog.Title>
          {holding.name && holding.name !== holding.ticker && (
            <p className="mt-1.5 truncate font-sans text-xs text-muted-foreground">{holding.name}</p>
          )}
        </div>
        <Dialog.Close aria-label="Close peek" className="-mr-2 grid size-11 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-muted">
          <X size={20} />
        </Dialog.Close>
      </div>

      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-5 py-5">
        <div>
          <p className="ui-label text-muted-foreground">
            Position value
          </p>
          <p className="type-figure text-2xl tabular-nums leading-tight text-foreground">
            <AnimatedCurrency value={value} currency={currency} />
          </p>
          <p className={`mt-0.5 text-sm tabular-nums ${pnl >= 0 ? "text-emerald-700" : "text-red-600"}`}>
            {quote == null ? <span className="text-muted-foreground">At cost · no price</span> : <>
              {pnl > 0 ? "+" : ""}{formatCurrency(pnl, currency)}
              {cost > 0 && <span className="ml-1.5">({formatPercent(pnlPct)})</span>}
            </>}
          </p>
          <div className="mt-4 grid grid-cols-3 gap-3 border-y py-4 [overflow-wrap:anywhere]">
            <div className="min-w-0">
              <p className="ui-label text-muted-foreground">Shares</p>
              <p className="mt-1 text-sm font-medium tabular-nums text-foreground">
                {holding.quantity.toLocaleString()}
              </p>
            </div>
            <div className="min-w-0">
              <p className="ui-label text-muted-foreground">Avg cost</p>
              <p className="mt-1 text-sm font-medium tabular-nums text-foreground">
                {holding.average_cost_native != null
                  ? formatCurrency(holding.average_cost_native, holding.currency || "GBP")
                  : formatCurrency(holding.average_cost_basis, currency)}
              </p>
            </div>
            <div className="min-w-0">
              <p className="ui-label text-muted-foreground">Weight</p>
              <p className="mt-1 text-sm font-medium tabular-nums text-foreground">
                {totalValue > 0 ? weightLabel(allocationPct) : "—"}
              </p>
            </div>
          </div>
          <PriceSparkline
            holdingId={holding.id}
            className="mt-4"
            investorProfile={investorProfile}
          />
        </div>

        {/* Status */}
        {hasThesis && <div className="space-y-1">
          <p className={`ui-label ${statusCopy.tone}`}>
            {statusCopy.eyebrow}
          </p>
          <p className="mt-1 font-sans text-sm leading-relaxed text-foreground/90">{statusCopy.headline}</p>
          {statusCopy.detail && <p className="mt-0.5 text-sm leading-relaxed text-muted-foreground">{statusCopy.detail}</p>}
        </div>}

        {/* Earnings */}
        {earnings && (
          <div className="product-panel flex items-center justify-between gap-3 border border-sky-500/25 bg-sky-500/8 px-4 py-3">
            <div>
              <p className="ui-label text-sky-700">
                Earnings
              </p>
              <p className="mt-1 font-sans text-xs leading-relaxed text-foreground/82">
                {earnings.days_until === 0
                  ? "Reports today."
                  : earnings.days_until === 1
                    ? "Reports tomorrow."
                    : `Reports in ${earnings.days_until} days.`}
              </p>
            </div>
            <span className="text-xs text-muted-foreground">{formatDate(earnings.report_date)}</span>
          </div>
        )}

        {/* Written case */}
        {hasThesis && thesis ? (
          <div className="space-y-4 border-t pt-5">
            <div className="space-y-4">
              <p className="ui-label text-muted-foreground">
                {investorProfile === "thesis_driven" ? "Your thesis" : "Your reason"}
              </p>
              <div className="mt-2">
                <p className="font-sans text-base leading-relaxed text-foreground/90">
                  {thesis.why_own_it}
                </p>
              </div>
            </div>
            <div className="grid gap-3">
              {thesis.must_remain_true && (
                <div className="border-t border-border/50 pt-3">
                  <p className="ui-label text-muted-foreground">
                    Still true if
                  </p>
                  <p className="mt-1.5 font-sans text-[13px] leading-relaxed text-foreground/80">
                    {thesis.must_remain_true}
                  </p>
                </div>
              )}
              {thesis.what_would_change_my_mind && (
                <div className="border-t border-border/50 pt-3">
                  <p className="ui-label text-muted-foreground">
                    Breaks if
                  </p>
                  <p className="mt-1.5 font-sans text-[13px] leading-relaxed text-foreground/80">
                    {thesis.what_would_change_my_mind}
                  </p>
                </div>
              )}
              <p className="text-xs text-muted-foreground">
                Updated {formatDate(thesis.updated_at)}
              </p>
            </div>
          </div>
        ) : (
          <div className="border-t pt-5">
            <p className="font-medium">Why do you own {cleanTicker(holding.ticker)}?</p>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{statusCopy.detail}</p>
          </div>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center gap-2 border-t border-border/60 px-5 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
        <Link
          href={hasThesis ? positionHref : positionBlindSpotHref(holding.ticker)}
          className="flex min-h-11 flex-1 items-center justify-center bg-primary px-4 py-2.5 text-center ui-label rounded-md text-primary-foreground transition-colors hover:bg-primary/90"
        >
          {hasThesis ? "Open position" : `Write ${writtenNoun}`}
        </Link>
        {hasLivePulse && (
          <Link
            href={positionMonitoringHref(holding.ticker)}
            className="flex min-h-11 flex-1 items-center justify-center border border-primary/30 px-4 py-2.5 text-center ui-label rounded-md text-primary transition-colors hover:border-primary/60"
          >
            Review evidence
          </Link>
        )}
      </div>
    </>
  );
}

"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";

import { cleanTicker } from "@/components/portfolio/position-card";
import { formatAssumptionLabel } from "@/lib/assumption-label";
import {
  coachOutcomeCopy,
  decisionMemoryCta,
  patternKindCopy,
} from "@/lib/dashboard-memory";
import { positionDecisionTrailHref } from "@/lib/position-links";
import { cn } from "@/lib/utils";
import type {
  DashboardCoachMemory,
  DashboardRecentDecision,
  DashboardWorkspace,
  DashboardWorkspaceItem,
} from "@/types";

function toneClasses(tone: string | null | undefined) {
  if (tone === "warning") {
    return {
      panel: "border-amber-500/25 bg-card",
      pill: "border-amber-600/20 bg-amber-600/10 text-amber-800",
    };
  }
  if (tone === "calm") {
    return {
      panel: "border-emerald-500/25 bg-card",
      pill: "border-emerald-600/20 bg-emerald-600/10 text-emerald-800",
    };
  }
  return {
    panel: "border-border/70 bg-card",
    pill: "border-border bg-background text-foreground/70",
  };
}

function livePressureCopy(args: {
  currentPressure: DashboardWorkspaceItem | null;
  investorProfile: DashboardWorkspace["investor_profile"];
}) {
  const { currentPressure, investorProfile } = args;
  if (!currentPressure || currentPressure.decision_state === "calm") return null;

  const ticker = cleanTicker(currentPressure.holding.ticker);
  const assumption = formatAssumptionLabel(currentPressure.assumption_label, investorProfile, {
    maxLength: 72,
    sentenceCaseFallback: true,
  });

  return `For ${ticker}, does the new evidence change your view on ${assumption}?`;
}

function decisionVerb(entry: DashboardRecentDecision) {
  if (entry.action === "invalidated") return "Closed the case";
  if (entry.action === "lowered_confidence") return "Lowered confidence";
  if (entry.action === "reaffirmed") return "Reaffirmed";
  if (entry.action === "not_relevant") return "Dismissed";
  if (entry.entry_type === "reason_updated") return "Updated";
  if (entry.entry_type === "post_earnings_review") return "Reviewed earnings";
  if (entry.entry_type === "quarterly_review") return "Quarterly review";
  return "Reviewed";
}

function timeAgo(iso: string) {
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 3600) return `${Math.max(1, Math.floor(diffSec / 60))}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  const days = Math.floor(diffSec / 86400);
  if (days < 30) return `${days}d ago`;
  return `${Math.floor(days / 30)}mo ago`;
}

export function BehavioralMemoryStrip({
  workspace,
  coachMemory,
}: {
  workspace: DashboardWorkspace;
  coachMemory: DashboardCoachMemory | null;
}) {
  const { decision_memory: memory, recent_decisions: recentDecisions, top_decision: currentPressure, investor_profile: investorProfile } = workspace;
  const coachOutcome = coachOutcomeCopy(coachMemory);

  const tone = toneClasses(memory.primary_pattern?.tone);
  const patternMeta = patternKindCopy(memory.primary_pattern?.kind);
  const livePressure = livePressureCopy({
    currentPressure,
    investorProfile,
  });
  const decisionTrailHref = recentDecisions[0]
    ? positionDecisionTrailHref(recentDecisions[0].ticker)
    : "/dashboard/quarterly-review#decision-patterns";
  const hasFollowThroughStats = Boolean(
    coachOutcome && (
      coachOutcome.summary.resolved > 0 ||
      coachOutcome.summary.acted > 0 ||
      coachOutcome.summary.helpful > 0 ||
      coachOutcome.summary.hurt > 0
    ),
  );
  const summaryChips = [
    memory.resolved_count > 0 ? `Closed ${memory.resolved_count}` : null,
    memory.open_followups_count > 0 ? `Waiting ${memory.open_followups_count}` : null,
  ].filter((value): value is string => Boolean(value));

  if (!recentDecisions.length && !memory.primary_pattern && !hasFollowThroughStats && !memory.open_followups_count) return null;

  return (
    <details className="border-t">
      <summary className="py-5 font-medium text-primary">Decision history and patterns</summary>
      <section className="grid gap-4 xl:grid-cols-12">
      <div className={cn("product-panel border p-5 sm:p-6 xl:col-span-5", tone.panel)}>
        <div className="space-y-5">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="border border-border/70 bg-background/80 px-2 py-1 ui-label text-muted-foreground">
                Decision patterns
              </span>
              <span className={cn("border px-2 py-1 ui-label", tone.pill)}>
                {memory.has_pattern ? patternMeta.chip : "Learning"}
              </span>
            </div>
            <h2 className="max-w-2xl type-title text-[1.6rem] leading-tight text-foreground sm:text-[1.9rem]">
              {memory.has_pattern && memory.primary_pattern
                ? memory.primary_pattern.headline
                : "No recurring pattern yet."}
            </h2>
            <p className="max-w-2xl font-sans text-sm leading-relaxed text-foreground/82">
              {memory.has_pattern && memory.primary_pattern
                ? memory.primary_pattern.detail
                : "Patterns appear after at least three similar decisions have follow-up results."}
            </p>
          </div>

          {summaryChips.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {summaryChips.map((chip) => (
                <span
                  key={chip}
                  className="border border-border/60 bg-background/70 px-2.5 py-1 ui-label text-muted-foreground"
                >
                  {chip}
                </span>
              ))}
            </div>
          )}

          {livePressure && (
            <div className="border-t border-border/50 pt-4">
              <p className="ui-label text-muted-foreground">
                Why this matters now
              </p>
              <p className="mt-2 font-sans text-sm leading-relaxed text-foreground/82">
                {livePressure}
              </p>
            </div>
          )}

          <Link
            href={memory.has_pattern ? patternMeta.href : "/dashboard/quarterly-review#decision-patterns"}
            className="inline-flex items-center gap-2 border border-primary/25 bg-background/72 px-3 py-2 ui-label rounded-md text-primary transition-colors hover:border-primary/45"
          >
            {decisionMemoryCta(memory)}
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      <div className="product-panel border border-border/70 bg-background/88 p-5 sm:p-6 xl:col-span-3">
        <div className="space-y-5">
          <div className="space-y-2">
            <p className="ui-label text-muted-foreground">
              Outcomes
            </p>
            <h3 className="type-title text-[1.4rem] leading-tight text-foreground">
              After a review prompt
            </h3>
            <p className="font-sans text-sm leading-relaxed text-foreground/82">
              {coachOutcome?.body ?? "After you respond to a prompt, we compare the decision with the next check."}
            </p>
          </div>

          {hasFollowThroughStats ? (
            <div className="grid grid-cols-2 gap-2">
              <div className="border border-border/60 bg-background/70 px-3 py-3">
                <p className="ui-label text-muted-foreground">
                  Resolved later
                </p>
                <p className="mt-2 type-figure text-2xl leading-none text-foreground">
                  {coachOutcome?.summary.resolved ?? 0}
                </p>
              </div>
              <div className="border border-border/60 bg-background/70 px-3 py-3">
                <p className="ui-label text-muted-foreground">
                  Acted on prompt
                </p>
                <p className="mt-2 type-figure text-2xl leading-none text-foreground">
                  {coachOutcome?.summary.acted ?? coachMemory?.acted_count ?? 0}
                </p>
              </div>
              <div className="border border-emerald-700/15 bg-emerald-500/8 px-3 py-3">
                <p className="ui-label text-emerald-800">
                  Matched
                </p>
                <p className="mt-2 type-figure text-2xl leading-none text-emerald-900">
                  {coachOutcome?.summary.helpful ?? 0}
                </p>
              </div>
              <div className="border border-amber-700/15 bg-amber-500/8 px-3 py-3">
                <p className="ui-label text-amber-800">
                  Went against
                </p>
                <p className="mt-2 type-figure text-2xl leading-none text-amber-900">
                  {coachOutcome?.summary.hurt ?? 0}
                </p>
              </div>
            </div>
          ) : null}
          {coachOutcome && coachOutcome.summary.resolved > 0 && (
            <details className="text-sm leading-relaxed text-muted-foreground">
              <summary className="py-2 font-medium text-primary">How we compare</summary>
              We check whether the figures met your limits after you stood by a case, or missed one after you ruled it out.
              For dismissed updates, we check for another serious warning about the same assumption.
              These are follow-ups, not investment returns.
            </details>
          )}
        </div>
      </div>

      <div className="product-panel border border-border/70 bg-background/88 p-5 sm:p-6 xl:col-span-4">
        <div className="space-y-4">
          <div className="space-y-2">
            <p className="ui-label text-muted-foreground">
              Decision trail
            </p>
            <h3 className="type-title text-[1.4rem] leading-tight text-foreground">
              Recent decisions
            </h3>
          </div>

          {recentDecisions.length > 0 ? (
            <div className="space-y-3">
              {recentDecisions.slice(0, 3).map((entry) => (
                <Link
                  key={`${entry.holding_id}:${entry.created_at}`}
                  href={positionDecisionTrailHref(entry.ticker)}
                  className="block border border-border/60 bg-background/70 px-3 py-3 transition-colors hover:border-foreground/20"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 space-y-1">
                      <p className="font-sans text-sm text-foreground">
                        <span className="font-medium">{cleanTicker(entry.ticker)}</span>
                        <span className="text-foreground/55"> · {decisionVerb(entry)}</span>
                      </p>
                      <p className="font-sans text-xs leading-relaxed text-muted-foreground">
                        {formatAssumptionLabel(entry.assumption_label, investorProfile, {
                          maxLength: 60,
                          sentenceCaseFallback: true,
                        })}
                      </p>
                    </div>
                    <span className="shrink-0 ui-label text-muted-foreground">
                      {timeAgo(entry.created_at)}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <div className="border border-dashed border-border/70 bg-background/55 px-3 py-4">
              <p className="font-sans text-sm leading-relaxed text-foreground/78">
                As you close reviews, reaffirm your reason, or rewrite it, the recent decisions will start to collect here.
              </p>
            </div>
          )}

          <Link
            href={decisionTrailHref}
            className="inline-flex items-center gap-2 ui-label text-primary transition-colors hover:text-primary/75"
          >
            View decision trail
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>
      </section>
    </details>
  );
}

"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";

import type { DashboardAction } from "@/lib/dashboard-action-queue";
import { cn } from "@/lib/utils";

function ActionCard({
  action,
  primary = false,
  onCoachAct,
  onCoachSkip,
  onActionOpen,
}: {
  action: DashboardAction;
  primary?: boolean;
  onCoachAct?: (target: NonNullable<DashboardAction["coachTarget"]>) => Promise<void>;
  onCoachSkip?: () => Promise<void>;
  onActionOpen?: (action: DashboardAction) => void;
}) {
  return (
    <div className="flex flex-col justify-between gap-4 py-5 sm:flex-row sm:items-center">
      <div className="max-w-2xl">
        <h3 className="font-semibold leading-snug">
          {action.ticker && !action.title.includes(action.ticker) && `${action.ticker} · `}{action.title}
        </h3>
        <p className="mt-1 text-sm leading-relaxed text-muted-foreground">{action.detail}</p>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-3 sm:max-w-xs sm:justify-end">
        {action.coachTarget && onCoachAct ? (
          <button
            type="button"
            onClick={() => void onCoachAct(action.coachTarget!)}
            className={cn(
              "inline-flex min-h-11 items-center gap-2 rounded-md border px-4 text-sm font-medium transition-colors",
              primary
                ? "border-primary/35 bg-primary text-primary-foreground hover:bg-primary/90"
                : "border-primary/25 bg-background/72 text-primary hover:border-primary/55",
            )}
          >
            {action.ctaLabel}
            <ArrowRight className="h-3 w-3" />
          </button>
        ) : (
          <Link
            href={action.href}
            onClick={() => onActionOpen?.(action)}
            className={cn(
              "inline-flex min-h-11 items-center gap-2 rounded-md border px-4 text-sm font-medium transition-colors",
              primary
                ? "border-primary/35 bg-primary text-primary-foreground hover:bg-primary/90"
                : "border-primary/25 bg-background/72 text-primary hover:border-primary/55",
            )}
          >
            {action.ctaLabel}
            <ArrowRight className="h-3 w-3" />
          </Link>
        )}
        {action.secondaryHref && action.secondaryLabel && (
          <Link
            href={action.secondaryHref}
            onClick={() => onActionOpen?.(action)}
            className="ui-label text-muted-foreground transition-colors hover:text-foreground"
          >
            {action.secondaryLabel}
          </Link>
        )}
        {action.coachTarget && onCoachSkip && (
          <button
            type="button"
            onClick={() => void onCoachSkip()}
            className="ui-label text-muted-foreground transition-colors hover:text-foreground"
          >
            Not now
          </button>
        )}
      </div>
    </div>
  );
}

export function DashboardActionCenter({
  actions,
  onCoachAct,
  onCoachSkip,
  onActionOpen,
}: {
  actions: DashboardAction[];
  onCoachAct?: (target: NonNullable<DashboardAction["coachTarget"]>) => Promise<void>;
  onCoachSkip?: () => Promise<void>;
  onActionOpen?: (action: DashboardAction) => void;
}) {
  if (actions.length === 0) return null;

  const [primary, ...remaining] = actions;
  const decisions = remaining.filter((action) => action.kind === "decision");
  const secondary = remaining.filter((action) => action.kind !== "decision");

  return (
    <section aria-label="Portfolio tasks" className="product-panel px-4 sm:px-6">
      <ActionCard action={primary} primary onCoachAct={onCoachAct} onCoachSkip={onCoachSkip} onActionOpen={onActionOpen} />
      {decisions.map((action) => (
        <div key={action.key} className="border-t">
          <ActionCard action={action} onActionOpen={onActionOpen} />
        </div>
      ))}
      {secondary.length > 0 && (
        <details className="border-t">
          <summary className="py-3 text-sm font-medium text-primary">
            {secondary.length} more {secondary.length === 1 ? "task" : "tasks"}
          </summary>
          <div className="divide-y">
            {secondary.map((action) => (
              <ActionCard key={action.key} action={action} onCoachAct={onCoachAct} onCoachSkip={onCoachSkip} onActionOpen={onActionOpen} />
            ))}
          </div>
        </details>
      )}
    </section>
  );
}

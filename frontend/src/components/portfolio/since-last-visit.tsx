"use client";

import type { PortfolioTrend, PortfolioSummary } from "@/types";

interface SinceLastVisitProps {
  summary: PortfolioSummary;
  trend: PortfolioTrend | null;
}

export function SinceLastVisit({ summary, trend }: SinceLastVisitProps) {
  if (!trend || !trend.snapshot_date) return null;

  const date = new Date(trend.snapshot_date + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric", month: "short", timeZone: "UTC",
  });
  const changes: string[] = [];

  if (trend.new_event_count > 0) {
    changes.push(`${trend.new_event_count} evidence item${trend.new_event_count !== 1 ? "s" : ""} checked`);
  }

  if (trend.holdings_count != null && summary.holdings_count !== trend.holdings_count) {
    const diff = summary.holdings_count - trend.holdings_count;
    changes.push(`${diff > 0 ? "+" : ""}${diff} holding${Math.abs(diff) !== 1 ? "s" : ""}`);
  }

  if (changes.length === 0) {
    return null;
  }

  return (
    <p className="border-t py-4 text-sm leading-relaxed text-muted-foreground">
      Since {date}: {changes.join(" · ")}
    </p>
  );
}

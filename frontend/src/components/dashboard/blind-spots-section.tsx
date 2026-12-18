"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import type { DashboardBlindSpot, DashboardWorkspace } from "@/types";
import { cleanTicker } from "@/components/portfolio/position-card";
import { positionBlindSpotHref, positionDetailHref } from "@/lib/position-links";

function investorNoun(investorProfile: DashboardWorkspace["investor_profile"]) {
  if (investorProfile === "hearsay_driven") return "reason";
  if (investorProfile === "thesis_driven") return "thesis";
  return "reason";
}

function blindSpotCta(
  blindSpot: DashboardBlindSpot,
  investorProfile: DashboardWorkspace["investor_profile"],
) {
  const noun = investorNoun(investorProfile);
  switch (blindSpot.blind_spot_kind) {
    case "missing":
      return investorProfile === "hearsay_driven" ? "Write reason" : "Write thesis";
    case "review_overdue":
      return `Refresh ${noun}`;
    default:
      return `Clarify ${noun}`;
  }
}

function cadenceLine(blindSpot: DashboardBlindSpot) {
  if (blindSpot.days_since_thesis_update == null || blindSpot.review_cadence_days == null) {
    return null;
  }

  return `${blindSpot.days_since_thesis_update}d old · revisit every ${blindSpot.review_cadence_days}d`;
}

function sectionHeadline(
  blindSpots: DashboardBlindSpot[],
  investorProfile: DashboardWorkspace["investor_profile"],
) {
  const noun = investorNoun(investorProfile);
  const pluralNoun = noun === "thesis" ? "theses" : "reasons";
  const missingCount = blindSpots.filter((spot) => spot.blind_spot_kind === "missing").length;
  const reviewDueCount = blindSpots.filter((spot) => spot.blind_spot_kind === "review_overdue").length;
  const tightenCount = blindSpots.length - missingCount - reviewDueCount;

  if (blindSpots.length === 1) {
    const kind = blindSpots[0]?.blind_spot_kind;
    if (kind === "missing") return `1 position still needs a ${noun}.`;
    if (kind === "review_overdue") return `1 ${noun} needs a refresh.`;
    return `1 ${noun} needs attention.`;
  }

  if (missingCount === blindSpots.length) return `${missingCount} positions still need a ${noun}.`;
  if (reviewDueCount === blindSpots.length) return `${reviewDueCount} ${pluralNoun} need a refresh.`;
  if (tightenCount === blindSpots.length) return `${tightenCount} ${pluralNoun} still need clarification.`;
  return `${blindSpots.length} need attention.`;
}

export function BlindSpotsSection({
  blindSpots,
  investorProfile,
}: {
  blindSpots: DashboardBlindSpot[];
  investorProfile: DashboardWorkspace["investor_profile"];
}) {
  if (blindSpots.length === 0) {
    return null;
  }

  return (
    <details className="product-panel px-5">
      <summary className="py-4 text-sm font-medium text-primary">
        {sectionHeadline(blindSpots, investorProfile)}
      </summary>
      <ul className="divide-y border-t">
        {blindSpots.map((spot) => (
          <li key={spot.holding.id} className="py-4 text-sm">
            <p className="font-semibold">{cleanTicker(spot.holding.ticker)}</p>
            <p className="mt-1 text-muted-foreground">{spot.reason}</p>
            {cadenceLine(spot) && <p className="mt-1 text-xs text-muted-foreground">{cadenceLine(spot)}</p>}
            <Link href={spot.blind_spot_kind === "missing"
                ? positionBlindSpotHref(spot.holding.ticker)
                : positionDetailHref(spot.holding.ticker)}
              className="inline-flex min-h-10 items-center gap-2 font-medium text-primary hover:underline">
              {blindSpotCta(spot, investorProfile)} <ArrowRight size={14} />
            </Link>
          </li>
        ))}
      </ul>
    </details>
  );
}

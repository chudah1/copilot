"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import useSWR from "swr";
import { fetcher } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { quietPair, quietSuggestion, unusedComparison, type QuietPair } from "@/lib/quiet-comparison";
import type { ResearchReturn } from "@/lib/research-return";
import { researchValuationPath, type ResearchValuation } from "@/lib/research-valuation";
import { startSavedComparison } from "@/lib/saved-comparison";

export function QuietComparison({ item }: { item: ResearchReturn }) {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const pair = isAuthenticated && !isLoading && quietPair(item);
  if (!pair) return null;
  return <Suggestion key={JSON.stringify([sessionVersion, pair])} pair={pair} />;
}

function useReport(ticker: string | null) {
  return useSWR<ResearchValuation>(ticker ? researchValuationPath(ticker, "") : null, fetcher,
    { shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 60_000 });
}

function Suggestion({ pair }: { pair: QuietPair }) {
  const [claim, setClaim] = useState<(() => boolean) | null>(null);
  const { left, right, measure } = pair;
  useEffect(() => {
    let active = true;
    void unusedComparison(left.ticker, right.ticker, measure).then(next => { if (active) setClaim(() => next); });
    return () => { active = false; };
  }, [left.ticker, right.ticker, measure]);

  const a = useReport(claim && left.ticker);
  const b = useReport(claim && right.ticker);
  if (!claim || a.error || b.error || a.isValidating || b.isValidating) return null;
  const suggestion = quietSuggestion(pair, a.data, b.data);
  if (!suggestion) return null;
  return <Link href={suggestion.href} prefetch={false} onNavigate={() => {
    if (claim()) startSavedComparison(suggestion.href);
    setClaim(null);
  }}>{suggestion.label}</Link>;
}

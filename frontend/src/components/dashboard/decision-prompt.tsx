"use client";

import useSWR from "swr";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { decisionPromptCopy, type DecisionMoment } from "@/lib/dashboard-memory";
import type { DashboardDecisionPattern } from "@/types";

const path = "/api/quarterly-review/patterns";

export function useDecisionPrompt(moment: DecisionMoment, enabled: boolean) {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const { data } = useSWR(
    enabled && isAuthenticated && !isLoading ? [path, sessionVersion] : null,
    () => api.get<{ patterns: DashboardDecisionPattern[] }>(path),
    { revalidateOnFocus: false, shouldRetryOnError: false, dedupingInterval: 60_000 },
  );
  return decisionPromptCopy(moment, data?.patterns);
}

export function DecisionPrompt({ moment }: { moment: DecisionMoment }) {
  const prompt = useDecisionPrompt(moment, true);
  return prompt ? <p className="border-l-2 border-primary/35 pl-3 text-sm leading-relaxed text-foreground/80">{prompt}</p> : null;
}

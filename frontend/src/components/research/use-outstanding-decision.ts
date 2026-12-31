"use client";

import useSWR from "swr";
import { fetcher } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { openLoopsKey, outstandingDecision } from "@/lib/outstanding-decision";
import type { DashboardOpenLoop } from "@/types";

export function useOutstandingDecision() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const key = openLoopsKey(isAuthenticated && !isLoading ? sessionVersion : null);
  const { data, error, isValidating } = useSWR(key, ([path]) => fetcher<DashboardOpenLoop[]>(path), {
    revalidateOnMount: true, revalidateOnFocus: true, shouldRetryOnError: false,
  });
  return {
    decision: key && !error && !isValidating && data ? outstandingDecision(data) : null,
    isLoading: isLoading || isValidating,
    error,
  };
}

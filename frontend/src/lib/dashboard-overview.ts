import { useCallback } from "react";
import useSWR, { useSWRConfig } from "swr";
import { fetcher } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { DashboardOverview } from "@/types";

const overviewPath = "/api/dashboard/overview";

export function useDashboardOverview({ enabled = true, refreshInterval = 0 } = {}) {
  const { sessionVersion } = useAuth();
  return useSWR(
    enabled ? [overviewPath, sessionVersion] : null,
    () => fetcher<DashboardOverview>(overviewPath),
    { refreshInterval },
  );
}

export function useInvalidateDashboardOverview() {
  const { sessionVersion } = useAuth();
  const { mutate } = useSWRConfig();
  // Clear all four sections together so a quick return cannot reuse a pre-edit snapshot.
  return useCallback(() => mutate([overviewPath, sessionVersion], undefined), [mutate, sessionVersion]);
}

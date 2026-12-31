import { useCallback } from "react";
import useSWR, { useSWRConfig } from "swr";
import { fetcher } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { openLoopsKey } from "@/lib/outstanding-decision";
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
  // A completed review must also disappear on a quick return to Home or Research.
  return useCallback(() => Promise.all([
    mutate([overviewPath, sessionVersion], undefined),
    mutate(openLoopsKey(sessionVersion), undefined),
  ]), [mutate, sessionVersion]);
}

"use client";

import { useCallback, useSyncExternalStore } from "react";
import { getChoice, observeCheck, subscribeChoice, type CheckStage } from "@/lib/activation";

export function useCheckExposure(stage: CheckStage | null) {
  const choice = useSyncExternalStore(subscribeChoice, getChoice, () => "disabled" as const);
  return useCallback((element: HTMLElement | null) => {
    if (element && stage && choice === "allow") return observeCheck(element, stage);
  }, [stage, choice]);
}

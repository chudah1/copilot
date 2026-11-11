import type { StressTestResult } from "@/types";

const STORAGE_KEY = "penkeep:pending-stress-test";
const MAX_AGE_MS = 24 * 60 * 60 * 1000;

export interface PendingStressTestIntent {
  ticker: string;
  draftThesis: string;
  result: StressTestResult;
  savedAt: number;
}

function normalizedTicker(ticker: string): string {
  return ticker.trim().toUpperCase();
}

export function savePendingStressTest(
  ticker: string,
  draftThesis: string,
  result: StressTestResult,
): void {
  if (typeof window === "undefined") return;

  const intent: PendingStressTestIntent = {
    ticker: normalizedTicker(ticker),
    draftThesis: draftThesis.trim(),
    result,
    savedAt: Date.now(),
  };

  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(intent));
  } catch {
    // A blocked or full session store should not stop the stress test itself.
  }
}

export function readPendingStressTest(ticker?: string): PendingStressTestIntent | null {
  if (typeof window === "undefined") return null;

  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;

    const intent = JSON.parse(raw) as PendingStressTestIntent;
    const expectedTicker = ticker ? normalizedTicker(ticker) : null;
    const isExpired = !Number.isFinite(intent.savedAt) || Date.now() - intent.savedAt > MAX_AGE_MS;
    const isWrongTicker = expectedTicker && normalizedTicker(intent.ticker) !== expectedTicker;

    if (!intent.result || isExpired) {
      sessionStorage.removeItem(STORAGE_KEY);
      return null;
    }
    if (isWrongTicker) return null;

    return intent;
  } catch {
    sessionStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export function clearPendingStressTest(ticker?: string): void {
  if (typeof window === "undefined") return;

  if (!ticker) {
    sessionStorage.removeItem(STORAGE_KEY);
    return;
  }

  const intent = readPendingStressTest(ticker);
  if (intent) sessionStorage.removeItem(STORAGE_KEY);
}

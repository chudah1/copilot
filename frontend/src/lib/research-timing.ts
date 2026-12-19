import { getApiBaseUrl } from "./api-base";
import { getChoice, measurementEnabled } from "./activation";

const key = "penkeep:research-start";

export function startResearch() {
  if (measurementEnabled && getChoice() !== "allow") return;
  try {
    const start = Number(sessionStorage.getItem(key));
    if (!start || Date.now() - start > 3_600_000) {
      sessionStorage.setItem(key, String(Date.now()));
      sessionStorage.removeItem(key + ":report");
      sessionStorage.removeItem(key + ":following");
    }
  } catch { /* Timing must not block research. */ }
}

export function recordMilestone(stage: "report" | "following") {
  if (measurementEnabled && getChoice() !== "allow") return;
  try {
    const start = Number(sessionStorage.getItem(key));
    const elapsed_ms = Date.now() - start;
    if (!start || elapsed_ms < 0 || elapsed_ms > 3_600_000 || sessionStorage.getItem(key + ":" + stage)) return;
    sessionStorage.setItem(key + ":" + stage, "1");
    void fetch(getApiBaseUrl() + "/api/research/timing", {
      method: "POST", credentials: "omit", referrerPolicy: "no-referrer", keepalive: true,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ stage, elapsed_ms }),
    }).catch(() => {});
  } catch { /* Storage disabled. */ }
}

import { getApiBaseUrl } from "./api-base.ts";
import { getChoice, timingKey } from "./activation.ts";

export function startResearch() {
  if (getChoice() !== "allow") return;
  try {
    const { start } = JSON.parse(sessionStorage.getItem(timingKey) ?? "{}");
    const now = Date.now();
    if (!Number.isFinite(start) || now < start || now - start > 3_600_000) {
      sessionStorage.setItem(timingKey, JSON.stringify({ start: now }));
    }
  } catch { /* Timing must not block research. */ }
}

export function recordMilestone(stage: "report" | "following") {
  if (getChoice() !== "allow" || document.visibilityState !== "visible") return;
  try {
    const session = JSON.parse(sessionStorage.getItem(timingKey) ?? "{}");
    const { start } = session;
    const elapsed_ms = Date.now() - start;
    if (!Number.isFinite(start) || elapsed_ms < 0 || elapsed_ms > 3_600_000 || session[stage]) return;
    sessionStorage.setItem(timingKey, JSON.stringify({ ...session, [stage]: true }));
    void fetch(getApiBaseUrl() + "/api/research/timing", {
      method: "POST", credentials: "omit", referrerPolicy: "no-referrer", keepalive: true,
      headers: { "Content-Type": "application/json", "X-Penkeep-Usage": "allow" }, body: JSON.stringify({ stage, elapsed_ms }),
    }).catch(() => {});
  } catch { /* Storage disabled. */ }
}

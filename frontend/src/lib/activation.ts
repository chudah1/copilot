import { getApiBaseUrl } from "./api-base.ts";

const legacyKeys = ["penkeep:usage:v2", "penkeep:usage:v1"];
const key = "penkeep:usage:v3";
const changed = "penkeep:usage-changed";
const lifetime = 90 * 24 * 60 * 60 * 1000;
const uuid = /^[a-f\d]{8}-[a-f\d]{4}-4[a-f\d]{3}-[89ab][a-f\d]{3}-[a-f\d]{12}$/i;
const measurementEnabled = process.env.NEXT_PUBLIC_ACTIVATION_METRICS === "true";
export const timingKey = "penkeep:research-timing:v3";

function disabled() {
  return !measurementEnabled || typeof window === "undefined" ||
    navigator.doNotTrack === "1" || ("globalPrivacyControl" in navigator && navigator.globalPrivacyControl === true);
}

function preference() {
  if (disabled()) return "disabled";
  try {
    // An earlier opt-in didn't cover comparisons or repeat engagement.
    const current = localStorage.getItem(key);
    const legacy = current ?? legacyKeys.map(k => localStorage.getItem(k)).find(v => v?.startsWith("decline:"));
    const [value, since] = (legacy ?? "").split(":");
    const age = Date.now() - Number(since);
    if (!(age >= 0 && age < lifetime)) return "undecided";
    return value === "decline" || uuid.test(value) ? value : "undecided";
  } catch { return "disabled"; }
}

export function getChoice() {
  const value = preference();
  if (value === "disabled" || value === "undecided" || value === "decline") return value;
  return "allow" as const;
}

export function usageVisitor(): string | null {
  const value = preference();
  return uuid.test(value) ? value : null;
}

export function subscribeChoice(listener: () => void) {
  function sync(event: StorageEvent) {
    if (event.key !== key && event.key !== null) return;
    clearTiming();
    listener();
  }
  window.addEventListener(changed, listener);
  window.addEventListener("storage", sync);
  return () => {
    window.removeEventListener(changed, listener);
    window.removeEventListener("storage", sync);
  };
}

function clearTiming() {
  try {
    sessionStorage.removeItem(timingKey);
  } catch { /* Tab storage may be blocked independently of local storage. */ }
}

export function setChoice(allow: boolean) {
  if (disabled()) return false;
  try {
    const next = allow ? "allow" : "decline";
    if (getChoice() === next) return true;
    const value = allow ? crypto.randomUUID() : "decline";
    localStorage.setItem(key, value + ":" + Date.now());
    for (const previous of legacyKeys) localStorage.removeItem(previous);
    clearTiming();
    window.dispatchEvent(new Event(changed));
    return getChoice() === next;
  } catch { return false; }
}

const saves = /^\/api\/(auth\/(register|google)|research\/following|theses|onboarding\/(profile|synthesize|drafts\/[\da-f-]+\/review))$/i;
const reviews = /^\/api\/(theses\/[\da-f-]+\/(claim-reviews|reaffirm|invalidate)|monitoring\/events\/[\da-f-]+\/review|quarterly-review\/current\/respond)$/i;
const coverage = /^\/api\/monitoring\/theses\/[\da-f-]+\/coverage\/passes\?/i;
const researchReview = /^\/api\/research\/(?:ideas\/[\da-f-]+|following\/[a-z0-9._-]+)\/review$/i;
const ideaFollow = /^\/api\/research\/ideas\/[\da-f-]+\/follow$/i;
function usageHeaders(visitor: string) {
  return { "X-Penkeep-Visitor": visitor, "X-Penkeep-Usage": "returns-v3" };
}

export function activationHeaders(method: string | undefined, path: string): Record<string, string> {
  if (typeof document === "undefined" || document.visibilityState !== "visible") return {};
  const write = (method === "POST" && (saves.test(path) || reviews.test(path) || researchReview.test(path))) ||
    (method === "PUT" && (ideaFollow.test(path) || /^\/api\/theses\/[\da-f-]+$/i.test(path)));
  // API.get omits the method. Don't tag hidden tabs, historical checks or unrelated reads.
  const read = (!method || method === "GET") && (path === "/api/onboarding/state" ||
    (coverage.test(path) && new URLSearchParams(path.split("?")[1]).get("live_only") === "true"));
  if (!write && !read) return {};
  const visitor = usageVisitor();
  return visitor ? usageHeaders(visitor) : {};
}

export type CheckStage = "seen_update" | "seen_quiet" | "seen_gap";
export function observeCheck(node: Element, stage: CheckStage) {
  if (getChoice() !== "allow" || typeof IntersectionObserver === "undefined") return;
  let visible = false;
  function report() {
    if (visible && document.visibilityState === "visible") recordVisit(stage);
  }
  const observer = new IntersectionObserver(entries => {
    visible = entries.at(-1)?.isIntersecting ?? false;
    report();
  });
  observer.observe(node);
  document.addEventListener("visibilitychange", report);
  return () => {
    visible = false;
    observer.disconnect();
    document.removeEventListener("visibilitychange", report);
  };
}
type Stage = "visit" | "research_started" | "report" | "follow_auth" | "comparison" | CheckStage;
const sent = new Map<Stage, { visitor: string; at: number }>();

export function recordVisit(stage: Stage) {
  const visitor = usageVisitor();
  if (!visitor || document.visibilityState !== "visible") return;
  const previous = sent.get(stage);
  const at = Date.now();
  if (previous?.visitor === visitor && at - previous.at < 30 * 60 * 1000) return;
  sent.set(stage, { visitor, at });
  function retryLater() {
    if (sent.get(stage)?.at === at) sent.delete(stage);
  }
  // Do not route telemetry through the auth client's refresh/redirect logic.
  try {
    void fetch(getApiBaseUrl() + "/api/research/activation", {
      method: "POST", credentials: "omit", keepalive: true, referrerPolicy: "no-referrer",
      headers: { "Content-Type": "application/json", ...usageHeaders(visitor) },
      body: JSON.stringify({ stage }),
    }).then(response => { if (!response.ok) retryLater(); }, retryLater);
  } catch { retryLater(); }
}

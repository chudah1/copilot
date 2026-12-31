import assert from "node:assert/strict";
import test from "node:test";

process.env.NEXT_PUBLIC_ACTIVATION_METRICS = "true";
process.env.NEXT_PUBLIC_API_URL = "http://localhost:8011";
const { activationHeaders, getChoice, observeCheck, recordVisit, setChoice } = await import("../src/lib/activation.ts");
const { startResearch, recordMilestone } = await import("../src/lib/research-timing.ts");

const storage = new Map<string, string>();
const session = new Map<string, string>();
const privacy = { doNotTrack: "0", globalPrivacyControl: false };
const doc = Object.assign(new EventTarget(), { visibilityState: "visible" });
const requests: RequestInit[] = [];
const follow = () => activationHeaders("POST", "/api/research/following");
test("a check must be on screen in a foreground tab, with consent, to count", () => {
  let intersect: (rows: { isIntersecting: boolean }[]) => void;
  let disconnected = false;
  Object.defineProperty(globalThis, "IntersectionObserver", { configurable: true, value: class {
    constructor(cb: typeof intersect) { intersect = cb; }
    observe() {}
    disconnect() { disconnected = true; }
  } });
  setChoice(true);
  const cleanup = observeCheck({} as Element, "seen_gap");
  intersect!([{ isIntersecting: false }]);
  doc.visibilityState = "hidden";
  intersect!([{ isIntersecting: true }]);
  assert.equal(requests.length, 0);
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.deepEqual(requests.map(r => JSON.parse(String(r.body))), [{ stage: "seen_gap" }]);
  cleanup?.();
  assert.ok(disconnected);
  const remove = observeCheck({} as Element, "seen_quiet");
  setChoice(false);
  intersect!([{ isIntersecting: true }]);
  remove?.();
  assert.equal(requests.length, 1);
});
test.beforeEach(() => {
  storage.clear();
  session.clear();
  requests.length = 0;
  privacy.doNotTrack = "0";
  privacy.globalPrivacyControl = false;
  doc.visibilityState = "visible";
  Object.defineProperties(globalThis, {
    window: { configurable: true, value: new EventTarget() },
    document: { configurable: true, value: doc },
    navigator: { configurable: true, value: privacy },
    sessionStorage: { configurable: true, value: {
      getItem: (key: string) => session.get(key),
      setItem: (key: string, value: string) => session.set(key, value),
      removeItem: (key: string) => session.delete(key),
    } },
    localStorage: { configurable: true, value: {
      getItem: (key: string) => storage.get(key),
      setItem: (key: string, value: string) => storage.set(key, value),
      removeItem: (key: string) => storage.delete(key),
    } },
  });
  globalThis.fetch = async (_, init) => {
    requests.push(init!);
    return new Response(null, { status: 204 });
  };
});

test("earlier permission doesn't cover decisions; declines still apply until expiry", () => {
  const old = crypto.randomUUID();
  storage.set("penkeep:usage:v1", "decline:" + Date.now());
  assert.equal(getChoice(), "decline");
  storage.set("penkeep:usage:v1", old + ":" + Date.now());
  assert.equal(getChoice(), "undecided");
  assert.deepEqual(activationHeaders("POST", "/api/theses/ab/claim-reviews"), {});
  assert.ok(setChoice(true));
  assert.equal(storage.has("penkeep:usage:v1"), false);
  assert.notEqual(follow()["X-Penkeep-Visitor"], old);
  assert.equal(follow()["X-Penkeep-Usage"], "returns-v3");
});

test("measuring useful returns needs fresh consent, but respects a previous refusal", () => {
  const old = crypto.randomUUID();
  storage.set("penkeep:usage:v2", "decline:" + Date.now());
  assert.equal(getChoice(), "decline");
  storage.set("penkeep:usage:v2", old + ":" + Date.now());
  assert.equal(getChoice(), "undecided");
  assert.deepEqual(follow(), {});
  recordVisit("comparison");
  assert.equal(requests.length, 0);
  assert.ok(setChoice(true));
  assert.equal(storage.has("penkeep:usage:v2"), false);
  assert.notEqual(follow()["X-Penkeep-Visitor"], old);
});

test("only opted-in writes and visible live checks/profile reads carry the new permission", () => {
  const coverage = "/api/monitoring/theses/ab-cd/coverage/passes";
  const live = coverage + "?live_only=true&limit=1";
  assert.deepEqual(activationHeaders(undefined, live), {});
  setChoice(true);
  for (const path of ["onboarding/profile", "theses/ab-cd/claim-reviews", "theses/ab-cd/reaffirm",
    "theses/ab-cd/invalidate", "monitoring/events/ab-cd/review", "quarterly-review/current/respond"]) {
    assert.deepEqual(activationHeaders("POST", "/api/" + path), follow());
    assert.deepEqual(activationHeaders("GET", "/api/" + path), {});
  }
  assert.deepEqual(activationHeaders(undefined, live), follow());
  assert.deepEqual(activationHeaders("GET", "/api/onboarding/state"), follow());
  assert.deepEqual(activationHeaders("GET", coverage + "?live_only=false"), {});
  assert.deepEqual(activationHeaders("GET", "/api/theses/ab/check-in"), {});
  doc.visibilityState = "hidden";
  assert.deepEqual(activationHeaders(undefined, live), {});
  assert.deepEqual(activationHeaders("GET", "/api/onboarding/state"), {});
  setChoice(false);
  assert.deepEqual(activationHeaders("POST", "/api/onboarding/profile"), {});
});

test("an opted-in foreground follow or review can count, but saves and background loads cannot", () => {
  const writes = [
    ["PUT", "/api/research/ideas/ab-cd/follow"],
    ["POST", "/api/research/ideas/ab-cd/review"],
    ["POST", "/api/research/following/BRK.B/review"],
  ] as const;
  setChoice(true);
  for (const [method, path] of writes) {
    assert.deepEqual(activationHeaders(method, path), follow());
    assert.deepEqual(activationHeaders("GET", path), {});
  }
  assert.deepEqual(activationHeaders("POST", "/api/research/ideas"), {});
  assert.deepEqual(activationHeaders("DELETE", "/api/research/ideas/ab-cd/follow"), {});
  doc.visibilityState = "hidden";
  for (const [method, path] of writes) assert.deepEqual(activationHeaders(method, path), {});
  doc.visibilityState = "visible";
  setChoice(false);
  for (const [method, path] of writes) assert.deepEqual(activationHeaders(method, path), {});
});

test("research timings need permission and do not survive withdrawal", (t) => {
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  startResearch();
  recordMilestone("report");
  assert.equal(session.size, 0);
  assert.ok(setChoice(true));
  startResearch();
  now += 1200;
  privacy.globalPrivacyControl = true;
  recordMilestone("report");
  privacy.globalPrivacyControl = false;
  doc.visibilityState = "hidden";
  recordMilestone("report");
  assert.equal(requests.length, 0);
  doc.visibilityState = "visible";
  recordMilestone("report");
  recordMilestone("report");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].body, '{"stage":"report","elapsed_ms":1200}');
  assert.deepEqual(requests[0].headers, { "Content-Type": "application/json", "X-Penkeep-Usage": "allow" });
  assert.equal(requests[0].credentials, "omit");
  assert.equal(requests[0].referrerPolicy, "no-referrer");
  assert.ok(setChoice(false));
  startResearch();
  assert.equal(session.size, 0);
  assert.ok(setChoice(true));
  recordMilestone("following");
  assert.equal(requests.length, 1);
  startResearch();
  now += 3_600_001;
  recordMilestone("following");
  assert.equal(requests.length, 1);
});

test("no identifier or events before permission, after withdrawal, or with privacy signals", () => {
  assert.equal(getChoice(), "undecided");
  recordVisit("visit");
  assert.equal(storage.size, 0);
  assert.deepEqual(follow(), {});
  assert.ok(setChoice(true));
  const original = follow();
  privacy.doNotTrack = "1";
  assert.equal(getChoice(), "disabled");
  recordVisit("visit");
  assert.deepEqual(follow(), {});
  privacy.doNotTrack = "0";
  privacy.globalPrivacyControl = true;
  assert.deepEqual(follow(), {});
  privacy.globalPrivacyControl = false;
  assert.ok(setChoice(false));
  recordVisit("visit");
  assert.deepEqual(follow(), {});
  assert.equal(requests.length, 0);
  assert.ok(setChoice(true));
  assert.notDeepEqual(follow(), original);
});

test("the same browser follows a signup through a save, but never tags unrelated requests", () => {
  assert.ok(setChoice(true));
  const headers = follow();
  assert.match(headers["X-Penkeep-Visitor"], /^[0-9a-f-]{36}$/);
  for (const path of ["auth/register", "auth/google", "theses", "onboarding/synthesize", "onboarding/drafts/ab-cd/review"]) {
    assert.deepEqual(activationHeaders("POST", "/api/" + path), headers);
  }
  assert.deepEqual(activationHeaders("PUT", "/api/theses/ab-cd"), headers);
  assert.deepEqual(activationHeaders("GET", "/api/research/following"), {});
  assert.deepEqual(activationHeaders("POST", "/api/auth/login"), {});
  assert.deepEqual(activationHeaders("POST", "/api/auth/google/challenge"), {});
  assert.deepEqual(activationHeaders("POST", "/api/theses/assist"), {});
});

test("hidden tabs and duplicate effects don't send visits; payload has only a stage", (t) => {
  const now = Date.now();
  const clock = t.mock.method(Date, "now", () => now);
  setChoice(true);
  doc.visibilityState = "hidden";
  recordVisit("report");
  doc.visibilityState = "visible";
  recordVisit("report");
  recordVisit("report");
  assert.equal(requests.length, 1);
  assert.deepEqual(requests[0].headers, { "Content-Type": "application/json", ...follow() });
  assert.equal(requests[0].credentials, "omit");
  assert.equal(requests[0].referrerPolicy, "no-referrer");
  assert.equal(requests[0].body, '{"stage":"report"}');
  clock.mock.mockImplementation(() => now + 86_400_000);
  recordVisit("report");
  assert.equal(requests.length, 2);
  clock.mock.mockImplementation(() => now + 90 * 86_400_000);
  recordVisit("visit");
  assert.equal(getChoice(), "undecided");
  assert.deepEqual(follow(), {});
  assert.equal(requests.length, 2);
});

test("storage restrictions and failed requests do not block the product or prevent a later retry", async () => {
  setChoice(true);
  const fetch = globalThis.fetch;
  globalThis.fetch = async () => { throw new Error("offline"); };
  recordVisit("visit");
  await Promise.resolve();
  globalThis.fetch = fetch;
  recordVisit("visit");
  assert.equal(requests.length, 1);
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new Error("blocked"); } });
  assert.equal(getChoice(), "disabled");
  assert.equal(setChoice(true), false);
  assert.deepEqual(follow(), {});
  recordVisit("research_started");
  assert.equal(requests.length, 1);
});

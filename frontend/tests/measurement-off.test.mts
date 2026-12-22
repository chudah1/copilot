import assert from "node:assert/strict";
import test from "node:test";

test("a build without metrics never starts timing, even with a previously saved opt-in", async () => {
  process.env.NEXT_PUBLIC_ACTIVATION_METRICS = "false";
  const { getChoice, recordVisit, activationHeaders } = await import("../src/lib/activation.ts");
  const { startResearch, recordMilestone } = await import("../src/lib/research-timing.ts");
  const calls: string[] = [];
  Object.defineProperties(globalThis, {
    window: { configurable: true, value: new EventTarget() },
    document: { configurable: true, value: { visibilityState: "visible" } },
    localStorage: { configurable: true, value: { getItem: () => crypto.randomUUID() + ":" + Date.now() } },
    sessionStorage: { configurable: true, value: {
      getItem() { calls.push("read"); return null; },
      setItem() { calls.push("write"); },
    } },
  });
  globalThis.fetch = async () => { calls.push("send"); return new Response(); };
  assert.equal(getChoice(), "disabled");
  startResearch();
  recordMilestone("report");
  recordVisit("visit");
  assert.deepEqual(activationHeaders("POST", "/api/auth/register"), {});
  assert.deepEqual(calls, []);
});

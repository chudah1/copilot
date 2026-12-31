import assert from "node:assert/strict";
import test from "node:test";
import { watchForeground } from "../src/lib/foreground-visit.ts";

test("only visible signed-in use suppresses reminders, without recording a page or analytics ID", (t) => {
  const doc = Object.assign(new EventTarget(), { visibilityState: "hidden" });
  Object.defineProperty(globalThis, "document", { configurable: true, value: doc });
  const requests: Request[] = [];
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async (url: string, options: RequestInit) => {
    requests.push(new Request(url, options));
    return new Response(null, { status: 204 });
  });
  const cleanup = watchForeground("https://api.example.org", () => "test-token");
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(requests.length, 0);
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, "POST");
  assert.equal(requests[0].url, "https://api.example.org/api/auth/foreground");
  assert.equal(requests[0].headers.get("Authorization"), "Bearer test-token");
  assert.equal(requests[0].body, null);
  assert.equal(requests[0].referrerPolicy, "no-referrer");
  now += 60 * 60 * 1000;
  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(requests.length, 1);
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(requests.length, 2);
  cleanup();
  now += 60 * 60 * 1000;
  doc.dispatchEvent(new Event("visibilitychange"));
  assert.equal(requests.length, 2);
});

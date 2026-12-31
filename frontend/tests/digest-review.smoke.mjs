import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try {
  ({ chromium } = createRequire(import.meta.url)("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const loop = {
  loop_key: "claim_review:thesis:general:first", loop_type: "claim_review",
  holding_id: "one", ticker: "NOW", title: "Renewals fell to 90%.",
  detail: "You expected renewals above 95%. Does that still hold?", age_days: 10,
  cta_href: "/dashboard/positions/NOW?tab=monitoring&event=first", cta_label: "Review evidence",
};
const digest = {
  id: "weekly", period_start: "2026-08-01", period_end: "2026-08-08", status: "ready",
  content: {
    html: '<div class="digest-email-actions">Duplicate action</div><p>Original figures</p>',
    open_loops: [{ ...loop, cta_href: "/dashboard/positions/NOW" }],
  },
};

test("mobile digest checks the live action, targets the event and hides the follow-up for a week", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const headers = {
    "access-control-allow-origin": new URL(baseURL).origin,
    "access-control-allow-credentials": "true",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "authorization, content-type",
  };
  let hidden;
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const reply = json => route.fulfill({ status: 200, headers, json });
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (path === "/api/auth/me") return reply({ id: "reader" });
    if (path === "/api/portfolio/pulse") return reply({ pulses: [] });
    if (path === "/api/digests/weekly") return reply(digest);
    if (path === "/api/dashboard/open-loops") return reply(hidden ? [] : [loop]);
    if (path === "/api/dashboard/open-loops/dismiss") hidden = request.postDataJSON();
    return reply({});
  });

  await page.goto("/digests/weekly");
  const action = page.getByRole("link", { name: "Review evidence for NOW" });
  assert.equal(await action.getAttribute("href"), loop.cta_href);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.getByText("Original report", { exact: false }).click();
  assert.ok(await page.getByText("Original figures").isVisible());
  assert.equal(await page.getByText("Duplicate action").isVisible(), false);
  await page.getByRole("button", { name: "Hide NOW follow-up for a week" }).click();
  await page.getByText("No actions are waiting from this digest.").waitFor();
  assert.deepEqual(hidden, { loop_key: loop.loop_key, dismiss_for_days: 7 });
  await page.reload();
  await page.getByText("No actions are waiting from this digest.").waitFor();
  assert.equal(await action.count(), 0);
  await page.getByText("Original report", { exact: false }).click();
  assert.ok(await page.getByText(loop.title, { exact: false }).isVisible());
});

test("idea-only readers can preview while email is paused and see the next check after opting in", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(6_000);
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const preview = { ...digest, id: "idea-preview", content: {
    digest_mode: "following", idea_count: 1, company_count: 0, following_count: 2, following_updated_count: 1,
    html: '<a href="/research/ideas?id=saved">Who supplies data centres?</a>',
  } };
  const emailed = { ...preview, id: "idea-email", sent_at: "2026-08-09", status: "sent" };
  let paused = true;
  let legacy = false;
  let generated = false;
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const headers = {
      "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "authorization, content-type",
    };
    const reply = json => route.fulfill({ status: 200, headers, json });
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (path === "/api/auth/me") return reply({ id: "reader" });
    if (path === "/api/portfolio/pulse") return reply({ pulses: [], next_digest_at: "2030-01-06T18:00:00Z" });
    if (path === "/api/settings") return reply({ email_enabled: true, digest_frequency: paused ? "none" : "weekly",
      following_alerts: true, idea_email: legacy ? undefined : "digest" });
    if (path === "/api/digests") return reply(generated ? [emailed, preview] : []);
    if (path === "/api/digests/generate") {
      generated = true;
      return reply(preview);
    }
    if (path === "/api/digests/idea-preview") return reply(preview);
    if (path === "/api/digests/idea-email") return reply(emailed);
    return reply({});
  });
  await page.goto("/digests");
  await page.getByText(/Digest emails are paused/).waitFor();
  assert.equal(await page.getByText(/Next digest check/).count(), 0);
  await page.getByRole("button", { name: "Preview digest" }).click();
  await page.getByRole("heading", { name: "Ideas you follow" }).waitFor();
  await page.getByText(/Saved in app/).waitFor();
  assert.equal(await page.getByRole("link", { name: "Who supplies data centres?" }).getAttribute("href"), "/research/ideas?id=saved");
  assert.equal(await page.getByRole("link", { name: "Choose email updates" }).getAttribute("href"), "/settings#idea-emails");
  paused = false;
  // Simulate a return visit after the reader changed their email setting.
  await page.goto("/digests");
  await page.getByText(/Next digest check: .*2030/).waitFor();
  await page.getByText(/only when.*change/i).waitFor();
  await page.getByRole("link", { name: /Emailed/ }).click();
  await page.getByText(/1 idea · 2 companies · 1 with updates · Emailed/).waitFor();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  legacy = true;
  await page.goto("/digests");
  await page.getByRole("link", { name: "Choose email updates" }).waitFor();
  assert.equal(await page.getByText(/Next digest check/).count(), 0, "legacy alerts never imply digest consent");
});

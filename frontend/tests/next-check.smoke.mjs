import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); }
catch (error) { if (error.code !== "MODULE_NOT_FOUND") throw error; }

const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const now = new Date().toISOString();
function revenue(value, period_end) {
  const url = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/report.htm";
  return { key: "revenue", value, period_end, label: "Revenue", unit: "USD", period: "annual",
    question: "What were sales?", as_of: "2026-04-01", sources: [{ url, period_end, filed_at: "2026-03-10" }] };
}

test("a private next check survives a failed save and can be edited or removed without changing a follow", {
  skip: !chromium && "Requires Playwright and Chromium",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(6000);
  await page.context().addCookies([{ name: "access_token", value: "fixture", url: baseURL }]);
  await page.addInitScript(() => {
    localStorage.setItem("penkeep_access_token", "fixture");
    localStorage.setItem("penkeep:usage:v3", "decline:" + Date.now());
  });
  const prior = revenue(41e6, "2024-12-31"), latest = revenue(47e6, "2025-12-31");
  const saved = { ticker: "V", company_name: "Visa", questions: [prior], reviewed: [prior], latest: [latest],
    checked_at: now, created_at: now, next_check: null };
  const errors = [], writes = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    const headers = { "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, PUT, OPTIONS", "access-control-allow-headers": "authorization, content-type" };
    const reply = (json, status = 200) => route.fulfill({ json, headers, status });
    if (request.method() === "OPTIONS" || path === "/api/auth/foreground") return route.fulfill({ status: 204, headers });
    if (request.method() === "GET") {
      if (path === "/api/auth/me") return reply({ id: "owner" });
      if (path === "/api/portfolio/pulse") return reply({ pulses: [] });
      if (path === "/api/research/following") return reply([saved]);
      return reply([]);
    }
    if (request.method() === "POST" && path === "/api/research/following/V/review") {
      saved.reviewed = [latest];
      return reply(saved);
    }
    writes.push({ path, method: request.method(), body: request.postDataJSON() });
    if (writes.length === 1) return reply({ detail: "Temporary error" }, 503);
    saved.next_check = request.postDataJSON().next_check;
    // A slow note response may contain figures older than the completed review.
    return reply({ ...saved, reviewed: [prior] });
  });
  await page.goto("/research?company=V");
  const button = name => page.getByRole("button", { name, exact: true });
  const input = page.getByRole("textbox", { name: "What would you want to check next?" });
  await button("Add a note for next time").click();
  await input.fill("Discard this draft.");
  await button("Cancel").click();
  await button("Mark as read").click();
  await input.waitFor();
  assert.equal(await input.inputValue(), "");
  assert.equal(writes.length, 0);
  const first = "Did sales keep growing?", second = "Did margins hold up?";
  await input.fill(" " + first + " ");
  await button("Save note").click();
  await page.getByRole("alert").filter({ hasText: /save/i }).waitFor();
  assert.equal(await input.inputValue(), " " + first + " ");
  await button("Save note").click();
  await page.getByText(first, { exact: true }).waitFor();
  assert.equal(await button("Mark as read").count(), 0);
  assert.equal(await page.evaluate(text =>
    [localStorage, sessionStorage].some(storage => JSON.stringify(storage).includes(text)), first), false);
  await button("Edit note").click();
  await input.fill(second);
  await button("Save note").click();
  await page.getByText(second, { exact: true }).waitFor();
  await button("Remove note").click();
  await button("Add a note for next time").click();
  assert.equal(await input.inputValue(), "");
  await button("Cancel").click();
  assert.deepEqual(writes, [first, first, second, null].map(next_check => ({
    path: "/api/research/following/V/next-check", method: "PUT", body: { next_check },
  })));
  assert.deepEqual(errors, []);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

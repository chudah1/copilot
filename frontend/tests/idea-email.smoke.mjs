import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); }
catch (error) { if (error.code !== "MODULE_NOT_FOUND") throw error; }
const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const id = "d256d393-07a0-44ab-9412-ee7fd74ef2d6";
const endpoint = "/api/research/ideas/" + id;
const path = "/research/ideas?id=" + id;
const url = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/report.htm";
const period_end = "2025-12-31", filed_at = "2026-03-02";
const revenue = { key: "revenue", question: "What were sales?", label: "Revenue", value: 47e6, unit: "USD",
  period: "annual", period_end, as_of: filed_at, sources: [{ url, period_end, filed_at }] };
const idea = { question: "Who earns money when I tap my card?", title: "Payments", mode: "guide",
  explanation: "Payment networks route payments.", counterpoint: "Shoppers also use cash.",
  companies: [{ ticker: "V", name: "Visa", cik: "1", role: "Network", connection: "Routes payments.", check: "Check sales." }] };
const track = { ticker: "V", reviewed: revenue, latest: revenue, checked_at: new Date().toISOString() };
const options = { skip: !chromium && "Requires Playwright and Chromium" };

async function setup(t) {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(6000);
  await page.context().addCookies([{ name: "access_token", value: "fixture", url: baseURL }]);
  await page.addInitScript(() => {
    localStorage.setItem("penkeep_access_token", "fixture");
    localStorage.setItem("penkeep:usage:v3", "decline:" + Date.now());
  });
  const settings = { display_name: "", email_enabled: true, following_alerts: true, following_digest: false,
    digest_frequency: "weekly", notification_sensitivity: "all", portfolio_currency: "GBP" };
  const saved = { id, idea, tracks: [], created_at: track.checked_at };
  const writes = [], errors = [];
  const failures = { save: false, load: false };
  page.on("pageerror", error => errors.push(error.message));
  t.after(() => assert.deepEqual(errors, []));
  await page.route("**/api/**", route => {
    const req = route.request(), pathname = new URL(req.url()).pathname;
    const headers = { "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, PUT, OPTIONS", "access-control-allow-headers": "authorization, content-type" };
    const reply = (json, status = 200) => route.fulfill({ json, headers, status });
    if (req.method() === "OPTIONS" || pathname === "/api/auth/foreground") return route.fulfill({ status: 204, headers });
    if (req.method() === "GET") {
      if (pathname === "/api/auth/me") return reply({ id: "owner" });
      if (pathname === "/api/settings") return failures.load ? reply({}, 503) : reply(settings);
      if (pathname === "/api/portfolio/pulse") return reply({ pulses: [] });
      if (pathname === "/api/portfolio/summary") return reply(null);
      if (pathname === endpoint) return reply(saved);
      if (pathname === "/api/research/companies/V") return reply({ ticker: "V", company_name: "Visa", status: "available",
        period: "annual", as_of: filed_at, filed_at, period_end, source_url: url, metrics: [revenue], history: [] });
      return reply([]);
    }
    if (pathname === endpoint + "/follow" && req.method() === "PUT") {
      saved.tracks = [track];
      return reply(saved);
    }
    writes.push([req.method(), pathname, req.postDataJSON()]);
    if (failures.save) return reply({}, 503);
    if (pathname === "/api/settings") return reply(Object.assign(settings, req.postDataJSON()));
    return reply({}, 404);
  });
  const choice = page.getByRole("combobox", { name: "Updates for all ideas you follow" });
  const button = name => page.getByRole("button", { name, exact: true });
  return { page, choice, button, writes, settings, saved, failures };
}

test("following an idea does not subscribe anyone, and the email choice survives a failed save", options, async t => {
  const { page, choice, button, writes, failures } = await setup(t);
  await page.goto(path);
  await button("Follow idea").click();
  await button("Start following").click();
  await choice.waitFor();
  assert.equal(await choice.inputValue(), "changes", "legacy alerts continue to apply");
  await choice.selectOption("digest");
  assert.deepEqual(writes, []);
  failures.save = true;
  await button("Save choice").click();
  await page.getByRole("alert").filter({ hasText: /save/i }).waitFor();
  assert.equal(await choice.inputValue(), "digest");
  failures.save = false;
  await button("Save choice").click();
  await page.getByRole("status").filter({ hasText: /choice saved/i }).waitFor();
  assert.deepEqual(writes, Array(2).fill(["PUT", "/api/settings", { idea_email: "digest" }]));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test("an existing idea keeps its own choice while emails or the digest are paused", options, async t => {
  const { page, choice, button, settings, saved, writes, failures } = await setup(t);
  saved.tracks = [track];
  Object.assign(settings, { idea_email: "digest", email_enabled: false, digest_frequency: "none" });
  failures.load = true;
  await page.goto(path);
  await page.getByRole("alert").filter({ hasText: /load your email choice/i }).waitFor();
  failures.load = false;
  await button("Retry").click();
  await choice.waitFor();
  assert.equal(await choice.inputValue(), "digest");
  const available = () => choice.evaluate(node => [...node.options].filter(o => !o.disabled).map(o => o.value));
  assert.deepEqual(await available(), ["app"]);
  await page.getByText(/Email is off/).waitFor();
  settings.email_enabled = true;
  await page.reload();
  await page.getByText(/Digests are off/).waitFor();
  assert.deepEqual(await available(), ["app", "changes"]);
  await choice.selectOption("app");
  await button("Save choice").click();
  await page.getByRole("status").filter({ hasText: /choice saved/i }).waitFor();
  assert.deepEqual(writes, [["PUT", "/api/settings", { idea_email: "app" }]]);
});

test("Settings saves only explicit changes and keeps company alerts separate from ideas", options, async t => {
  const { page, choice, button, settings, writes } = await setup(t);
  settings.idea_email = "app";
  await page.goto("/settings#idea-emails");
  await choice.waitFor();
  await page.waitForFunction(() => document.querySelector("#idea-emails")?.getBoundingClientRect().top < innerHeight);
  assert.equal(await choice.inputValue(), "app");
  const company = page.getByRole("switch", { name: "Email when company figures change" });
  assert.equal(await company.getAttribute("aria-checked"), "true");
  await choice.selectOption("changes");
  assert.deepEqual(writes, []);
  await button("Save").click();
  await button("Saved").waitFor();
  assert.deepEqual(writes, [["PUT", "/api/settings", { idea_email: "changes" }]]);
  settings.idea_email = "digest"; // Separate tab changes only idea emails.
  await company.click();
  await button("Save").click();
  await button("Saved").waitFor();
  assert.deepEqual(writes[1], ["PUT", "/api/settings", { following_alerts: false }]);
  assert.equal(await choice.inputValue(), "digest");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

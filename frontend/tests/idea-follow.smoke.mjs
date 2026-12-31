import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const load = createRequire(import.meta.url);
let chromium;
try {
  ({ chromium } = load("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const id = "45fad812-d9de-4083-a28d-24cfb0ee16ff";
const endpoint = `/api/research/ideas/${id}`;
const idea = {
  question: "How does a tap at checkout reach my bank?",
  title: "Contactless payments",
  explanation: "Payment networks pass requests from merchants to banks.",
  counterpoint: "Shoppers can also pay by bank transfer.",
  mode: "guide",
  companies: [
    { ticker: "V", name: "Visa", role: "Card network", connection: "Routes purchase requests.", check: "Check revenue." },
    { ticker: "MA", name: "Mastercard", role: "Alternative network", connection: "Routes approvals.", check: "Check net income." },
  ],
};

// Synthetic filings: only Visa gets a new period between visits.
function report(ticker, company_name, revenue, growth, income, period_end, filed_at) {
  const url = `https://www.sec.gov/Archives/edgar/data/${ticker === "V" ? 1 : 2}/000000000126000001/${ticker}-${period_end}.htm`;
  const sources = [{ url, filed_at, period_end }];
  return {
    ticker, company_name, status: "available", period: "ttm", as_of: filed_at, period_end, filed_at, source_url: url,
    history: [2024, 2025].map((year, i) => ({
      period_start: year + "-01-01", period_end: year + "-12-31", revenue: [30_000_000, 36_000_000][i],
      revenue_label: "Revenue", revenue_tag: "Revenues", source: { url, period_end: year + "-12-31", filed_at },
    })),
    metrics: [
      { key: "revenue", label: "Revenue", question: "What were sales?", unit: "USD", value: revenue, sources },
      { key: "revenue_growth", label: "Revenue growth", question: "Did sales grow?", unit: "percent", value: growth, sources },
      { key: "net_income", label: "Net income", question: "What profit remained?", unit: "USD", value: income, sources },
    ],
  };
}

function figure({ metrics, period, period_end, as_of }, key) {
  return { ...metrics.find(m => m.key === key), period, period_end, as_of };
}

test("mobile saved idea follows two figures, reviews one update and stops without removing the idea", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(10_000);
  page.on("pageerror", error => t.diagnostic(error.message));
  await page.addInitScript(() => {
    // Chromium sends keepalive requests outside Playwright's route interception.
    const send = window.fetch;
    window.fetch = (url, init) => send(url, init?.keepalive ? { ...init, keepalive: false } : init);
    localStorage.setItem("penkeep_access_token", "test-session");
    localStorage.setItem("penkeep:usage:v3", "73c06a16-a685-49fe-aacd-4b7cb11b6af7:" + Date.now());
  });
  const usage = [];
  const notes = [];
  let visa = report("V", "Visa", 41_000_000, 8, 6_000_000, "2026-03-31", "2026-05-04");
  const mastercard = report("MA", "Mastercard", 32_000_000, 5, 7_000_000, "2026-03-31", "2026-05-05");
  const saved = { id, idea, created_at: "2026-05-08T12:00:00Z", tracks: [] };
  const writes = [];
  const headers = {
    "access-control-allow-origin": new URL(baseURL).origin,
    "access-control-allow-credentials": "true",
    "access-control-allow-methods": "GET, PUT, POST, DELETE, OPTIONS",
    "access-control-allow-headers": "authorization, content-type, x-penkeep-visitor, x-penkeep-usage",
  };
  await page.route("**/api/**", route => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname;
    const reply = (json, status = 200) => route.fulfill({ status, headers, json });
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (path === "/api/auth/foreground") return route.fulfill({ status: 204, headers });
    if (path === "/api/dashboard/open-loops") return reply([]);
    if (method === "PUT" && path === endpoint + "/next-check") {
      assert.equal(request.headers().authorization, "Bearer test-session");
      assert.equal(request.headers()["x-penkeep-visitor"], undefined);
      const body = request.postDataJSON();
      notes.push(body);
      saved.next_check = body.next_check;
      return reply(saved);
    }
    if (path === "/api/research/activation") {
      usage.push(request.postDataJSON());
      return route.fulfill({ status: 204, headers });
    }
    if (method === "GET") {
      if (path === "/api/auth/me") return reply({ id: "test-user" });
      if (path === "/api/settings") return reply({ email_enabled: true, following_alerts: false });
      if (path === "/api/research/following") return reply([]);
      if (path === "/api/research/ideas") return reply([saved]);
      if (path === endpoint) return reply(saved);
      if (path === "/api/research/companies/V") return reply(visa);
      if (path === "/api/research/companies/MA") return reply(mastercard);
      if (path.endsWith("/profile")) return reply(null);
    } else {
      writes.push({ method, path, body: request.postDataJSON(), auth: request.headers().authorization });
      if (method === "PUT" && path === endpoint + "/follow") {
        saved.tracks = [figure(visa, "revenue"), figure(mastercard, "net_income")].map((reviewed, i) => ({
          ticker: idea.companies[i].ticker, reviewed, latest: reviewed, checked_at: new Date().toISOString(),
        }));
        return reply(saved);
      }
      if (method === "POST" && path === endpoint + "/review") {
        saved.tracks[0].reviewed = saved.tracks[0].latest;
        return reply(saved);
      }
      if (method === "DELETE" && path === endpoint + "/follow") {
        saved.tracks = [];
        return reply(saved);
      }
    }
    return reply({ detail: "No fixture for this request" }, 404);
  });

  const button = name => page.getByRole("button", { name, exact: true });
  const dialog = page.getByRole("dialog");
  const savedLink = page.locator(`a[href="/research/ideas?id=${id}"]`);
  const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.goto(`/research/ideas?id=${id}`);
  await button("Try an example update").waitFor().catch(async err => {
    t.diagnostic((await page.locator("body").innerText()).slice(0, 1000));
    throw err;
  });
  await button("Follow idea").click();
  await dialog.getByLabel("Figure for Visa").selectOption({ label: "Revenue" });
  await dialog.getByLabel("Figure for Mastercard").selectOption({ label: "Net income" });
  await fits();
  assert.ok(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth));
  assert.deepEqual(writes, [], "Choosing figures must not subscribe anyone yet");
  await dialog.getByRole("button", { name: "Start following" }).click();
  await button("Edit figures").waitFor();
  assert.equal(await button("Try an example update").count(), 0);
  const auth = "Bearer test-session";
  assert.deepEqual(writes, [{ method: "PUT", path: endpoint + "/follow", auth, body: { selections: [
    { ticker: "V", period: "ttm", key: "revenue" },
    { ticker: "MA", period: "ttm", key: "net_income" },
  ] } }]);

  visa = report("V", "Visa", 47_000_000, 11, 8_000_000, "2026-06-30", "2026-08-04");
  const checked_at = new Date().toISOString();
  saved.tracks[0] = { ...saved.tracks[0], latest: figure(visa, "revenue"), checked_at };
  await page.goto("/research");
  await savedLink.filter({ hasText: "Review update" }).click();
  await button("Mark as reviewed").waitFor();
  assert.equal(await button("Try an example update").count(), 0);
  await page.getByText("$41M").first().waitFor();
  await page.getByText("$47M").first().waitFor();
  await page.getByText("$47M").first().scrollIntoViewIfNeeded();
  assert.equal(writes.length, 1, "Opening a saved link never marks a figure as reviewed");
  await fits();
  await Promise.all([
    page.waitForResponse(response => response.request().method() === "POST" &&
      new URL(response.url()).pathname === endpoint + "/review"),
    button("Mark as reviewed").click(),
  ]);
  await page.getByText("$41M").first().waitFor({ state: "hidden" });
  await button("Mark as reviewed").waitFor({ state: "hidden" });
  assert.deepEqual(writes[1], { method: "POST", path: endpoint + "/review", auth, body: { items: [{ ticker: "V", checked_at }] } });
  await page.getByText(/next filing.*\$47M/i).waitFor();
  const note = "Did payment volumes rise as well?";
  await page.getByLabel("What would you want to check next?").fill(note);
  await button("Save note").click();
  await button("Edit note").waitFor();
  assert.deepEqual(notes, [{ next_check: note }]);
  await fits();
  assert.ok(!decodeURIComponent(page.url()).includes(note));
  assert.ok(!JSON.stringify(usage).includes(note));
  await page.goto("/research");
  await savedLink.waitFor();
  assert.doesNotMatch(await savedLink.innerText(), /Review update/i);
  visa = report("V", "Visa", 49_000_000, 14, 9_000_000, "2026-09-30", "2026-11-05");
  saved.tracks[0] = { ...saved.tracks[0], latest: figure(visa, "revenue"), checked_at: new Date().toISOString() };
  await page.goto("/research");
  await page.getByText(note, { exact: true }).waitFor();
  await savedLink.waitFor();
  await savedLink.click();
  await button("Edit note").waitFor();

  await button("Edit figures").click();
  const stop = dialog.getByRole("button", { name: "Stop following", exact: true });
  await stop.click();
  assert.equal(writes.length, 2, "Stopping needs confirmation");
  await stop.click();
  await dialog.waitFor({ state: "hidden" });
  await button("Follow idea").waitFor();
  await button("Try an example update").waitFor();
  assert.deepEqual(writes[2], { method: "DELETE", path: endpoint + "/follow", auth, body: null });
  await page.goto("/research");
  await savedLink.filter({ hasText: "Continue research" }).waitFor();
  await page.getByRole("heading", { name: idea.question }).waitFor();
  assert.equal(writes.length, 3, "No additional writes to company follows, settings, or the saved idea");
  if (process.env.PENKEEP_TEST_USAGE === "true" || usage.length) {
    assert.ok(usage.some(event => event.stage === "seen_update"), JSON.stringify(usage));
    assert.ok(usage.every(event => Object.keys(event).length === 1));
  }
});

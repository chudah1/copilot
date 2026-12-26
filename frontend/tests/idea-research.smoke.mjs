import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

// The browser suite can use a separate Playwright install via NODE_PATH.
const load = createRequire(import.meta.url);
let chromium;
try {
  ({ chromium } = load("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const example = "Who earns money when I pay by card?";
const idea = {
  question: example,
  title: "How a card payment travels",
  explanation: "Networks carry payment instructions between banks.",
  counterpoint: "Instant bank transfers can bypass card networks.",
  mode: "guide",
  companies: [
    { ticker: "V", name: "Visa", role: "Payment network", connection: "Visa routes card payments.", check: "Check processed transaction growth." },
    { ticker: "MA", name: "Mastercard", role: "Competing network", connection: "Mastercard connects issuing banks to sellers.", check: "Check cross-border volume." },
  ],
};
const id = "3c1c6b26-5f37-4453-b17d-334d81710970";
const filing = { url: "https://www.sec.gov/Archives/example", filed_at: "2026-05-01", period_end: "2026-03-31" };
const report = {
  period: "ttm", as_of: "2026-05-31", period_end: filing.period_end, filed_at: filing.filed_at, source_url: filing.url,
  metrics: [
    { key: "revenue", label: "Sales", unit: "USD", value: 42_000_000, sources: [filing] },
    { key: "revenue_growth", label: "Sales growth", unit: "percent", value: 13.7, sources: [filing] },
  ],
};

test("mobile idea research stays private, survives a report visit, and can be saved and reopened", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const submissions = [];
  const saves = [];
  let saved;

  async function openIdeas(signedIn) {
    const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
    if (signedIn) await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
    await page.route("**/api/**", route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const headers = {
        "access-control-allow-origin": new URL(baseURL).origin,
        "access-control-allow-credentials": "true",
        "access-control-allow-methods": "GET, POST, OPTIONS",
        "access-control-allow-headers": "authorization, content-type",
      };
      const reply = (json, status = 200) => route.fulfill({ status, headers, json });
      if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      if (path === "/api/auth/me" && signedIn) return reply({ id: "test-user" });
      if (path === "/api/research/following") return reply([]);
      if (path === "/api/research/ideas/explore" && request.method() === "POST") {
        const body = request.postDataJSON();
        submissions.push(body);
        return reply({ ...idea, question: body.question });
      }
      if (path === "/api/research/ideas" && request.method() === "POST") {
        saves.push({ body: request.postDataJSON(), auth: request.headers().authorization });
        saved = { id, idea: saves.at(-1).body.idea, created_at: "2026-06-01T12:00:00Z" };
        return reply(saved, 201);
      }
      if (path === "/api/research/ideas") return reply(saved ? [saved] : []);
      if (path === `/api/research/ideas/${id}` && saved) return reply(saved);
      if (path.endsWith("/profile")) return reply(null);
      if (path === "/api/research/companies/V") return reply({
        ...report, ticker: "V", company_name: "Visa", status: "available",
      });
      if (path === "/api/research/companies/MA") return reply({
        ticker: "MA", company_name: "Mastercard", status: "unavailable", period: "ttm",
        as_of: "2026-05-31", period_end: null, filed_at: null, source_url: null, metrics: [],
      });
      return reply({ detail: "No fixture for this request" }, 404);
    });
    await page.goto("/research/ideas");
    return page;
  }

  const guest = await openIdeas(false);
  const question = "How does the card fee at my private-shop-782 work?";
  await guest.getByRole("textbox", { name: "Your idea" }).fill(question);
  await guest.getByRole("button", { name: "Explore idea" }).click();
  for (const text of [idea.title, idea.explanation, idea.counterpoint, ...idea.companies.flatMap(c => [c.role, c.connection, c.check])]) {
    await guest.getByText(text).first().waitFor();
  }
  assert.deepEqual(submissions, [{ question }]);
  const register = guest.locator('main a[href^="/register?next="]').first();
  const next = new URL(await register.getAttribute("href"), baseURL).searchParams.get("next");
  assert.equal(new URL(next, baseURL).pathname, "/research/ideas");
  const urls = await guest.evaluate(() => [location.href, ...Array.from(document.links, link => link.href)]);
  assert.doesNotMatch(urls.join(" "), /private-shop-782/);
  await guest.getByText(/13\.7%|\$42M/).first().waitFor();
  await guest.locator('a[href="/research/V"]').first().waitFor();
  await guest.locator('a[href*="/research/V?compare=MA"]').first().waitFor();
  assert.ok(await guest.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await guest.locator('a[href="/research/MA"]').first().click();
  await guest.getByText(/No complete comparable four-quarter period/).waitFor();
  await guest.goBack();
  await guest.getByText(idea.title).first().waitFor();
  assert.deepEqual(submissions, [{ question }], "Back should restore the result without generating it again");
  assert.deepEqual(saves, []);

  const member = await openIdeas(true);
  await member.getByRole("button", { name: example }).click();
  await Promise.all([
    member.waitForResponse(response => response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/research/ideas"),
    member.getByRole("button", { name: "Save idea", exact: true }).click(),
  ]);
  assert.deepEqual(submissions, [{ question }, { question: example }]);
  assert.deepEqual(saves, [{ body: { idea }, auth: "Bearer test-session" }]);
  await member.goto("/research");
  const savedLink = member.locator(`a[href*="${id}"]`);
  await Promise.all([
    member.waitForResponse(response => response.request().method() === "GET" &&
      new URL(response.url()).pathname === `/api/research/ideas/${id}`),
    savedLink.click(),
  ]);
  await member.getByText(idea.title).first().waitFor();
  assert.equal(submissions.length, 2, "Reopening a saved idea should not regenerate it");
});

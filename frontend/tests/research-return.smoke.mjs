import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); }
catch (error) { if (error.code !== "MODULE_NOT_FOUND") throw error; }
const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
const id = "45fad812-d9de-4083-a28d-24cfb0ee16ff";
const now = new Date().toISOString();
const question = "Who earns money when I tap my card?";
const company = { ticker: "V", name: "Visa", cik: "1", role: "Network", connection: "Routes payments.", check: "Check sales." };
const idea = { question, title: "Cards", explanation: "Networks route payments.", counterpoint: "Cash is another option.", mode: "guide", companies: [company] };
const filing = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/report.htm";
function revenue(value, period_end) {
  return { key: "revenue", label: "Revenue", value, unit: "USD", question: "What were sales?", period: "annual",
    period_end, as_of: "2026-04-01", sources: [{ url: filing, period_end, filed_at: "2026-03-10" }] };
}
const reviewed = revenue(41e6, "2024-12-31");
const latest = revenue(47e6, "2025-12-31");
const track = { ticker: "V", latest, reviewed, checked_at: now };

test("saved work leads on mobile, except for a portfolio review or an explicit deep link", {
  skip: !chromium && "Requires Playwright and Chromium",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(8000);
  await page.context().addCookies([{ name: "access_token", value: "fixture", url: baseURL }]);
  await page.addInitScript(() => {
    localStorage.setItem("penkeep_access_token", "fixture");
    localStorage.setItem("penkeep:session-change", "fixture-session");
    localStorage.setItem("penkeep:usage:v3", "decline:" + Date.now());
  });
  const saved = { id, idea, created_at: now, tracks: [] };
  let ideas = [saved], companies = [], loops = [];
  const errors = [], writes = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", route => {
    const req = route.request(), path = new URL(req.url()).pathname;
    const headers = { "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "authorization, content-type" };
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (req.method() !== "GET" && path !== "/api/auth/foreground") writes.push(path);
    const data = {
      "/api/auth/me": { id: "owner" }, "/api/dashboard/open-loops": loops, "/api/dashboard/overview": { open_loops: loops },
      "/api/portfolio/pulse": { pulses: [] }, "/api/portfolio/summary": null, "/api/quarterly-review/current": null,
      "/api/research/ideas": ideas, "/api/research/following": companies,
    };
    if (path.endsWith("/valuation")) {
      const ticker = path.split("/")[4];
      const url = ticker === "V" ? filing : filing.replace("/1/", "/2/");
      const source = { url, period_end: latest.period_end, filed_at: "2026-03-10" };
      return route.fulfill({ headers, json: {
        ticker, company_name: ticker === "V" ? "Visa" : "Mastercard", status: "available",
        as_of: now.slice(0, 10), period_start: "2025-01-01", period_end: latest.period_end, revenue: 47e6,
        revenue_label: "Revenue", revenue_tag: "Revenues", net_income_tag: "NetIncomeLoss", net_income: 7e6,
        revenue_growth: 12, financial_sources: { revenue: [source], net_income: [source],
          revenue_growth: [source, { ...source, period_end: reviewed.period_end }] },
      } });
    }
    return route.fulfill({ json: path in data ? data[path] : [], headers });
  });
  const lead = page.getByRole("region", { name: "Pick up where you left off" });
  const action = lead.getByRole("link").first();
  for (const path of ["/dashboard", "/research", "/"]) {
    await page.goto(path);
    await action.waitFor();
    assert.match(await lead.innerText(), /Who earns money/);
    assert.doesNotMatch(await lead.innerText(), /checking|no change|following/i);
    assert.equal(await action.getAttribute("href"), "/research/ideas?id=" + id);
    assert.ok((await action.boundingBox()).y < 760);
  }
  saved.tracks = [track];
  await page.reload();
  await lead.getByText("$47M", { exact: true }).waitFor();
  if (process.env.PENKEEP_RETURN_CAPTURE) await page.screenshot({ path: process.env.PENKEEP_RETURN_CAPTURE });
  assert.match(await lead.innerText(), /\$41M/);
  assert.equal(await lead.locator("a[target=_blank]").getAttribute("href"), filing);
  loops = [{ loop_type: "claim_review", ticker: "ABC", title: "Renewals fell", cta_href: "/dashboard/positions/ABC?tab=monitoring&event=1" }];
  await page.goto("/research");
  await action.waitFor();
  assert.equal(await action.getAttribute("href"), loops[0].cta_href);
  loops = [];
  ideas = [];
  companies = [{ ticker: "V", company_name: "Visa", questions: [reviewed], reviewed: [reviewed], latest: [latest], checked_at: now, created_at: now }];
  await page.reload();
  await lead.getByText("$47M", { exact: true }).waitFor();
  await lead.locator("a[href*='company=V']").click();
  await page.getByRole("button", { name: "Mark as read" }).waitFor();
  assert.equal(await lead.count(), 0);
  companies[0].reviewed = [latest];
  await page.goto("/research");
  await lead.locator("a[href*='compare=MA']").waitFor();
  assert.equal(await lead.locator("a[href*='compare=']").count(), 1);
  companies[0].failed_at = now;
  await page.reload();
  await lead.getByText("Check incomplete").waitFor();
  assert.equal(await lead.locator("a[href*='compare=']").count(), 0);
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

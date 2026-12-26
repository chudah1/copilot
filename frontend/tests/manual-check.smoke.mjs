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

test("saving a new break condition stops a manual check and rejects a retry on its old slot", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL });
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  page.setDefaultTimeout(10000);
  const holding = {
    id: "one", ticker: "NOW", name: "ServiceNow", currency: "USD", quantity: 5, average_cost_basis: 90,
    current_value: 500, current_price: 100, portfolio_currency: "USD", preferred_currency: "USD",
  };
  let thesis = {
    id: "case", holding_id: holding.id, status: "active", confidence: "high", review_cadence_days: 90,
    why_own_it: "Customers keep spending.", what_would_change_my_mind: "Renewals fall below 90%.",
    created_at: "2026-12-23T09:00:00Z", updated_at: "2026-12-23T09:00:00Z", source: "user", thesis_kind: "company",
  };
  let checks = 0;
  let pulses = 0;
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const headers = {
      "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, PUT, OPTIONS", "access-control-allow-headers": "authorization, content-type",
    };
    const reply = json => route.fulfill({ headers, json });
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (path === "/api/auth/me") return reply({ id: "user" });
    if (path === "/api/portfolio/holdings") return reply([holding]);
    if (path === "/api/theses/holding/one") return reply([thesis]);
    if (path === "/api/theses/case" && req.method() === "PUT") {
      thesis = { ...thesis, ...req.postDataJSON(), updated_at: "2026-12-23T09:10:00Z" };
      return reply(thesis);
    }
    if (path === "/api/monitoring/holdings/one/check-now") {
      checks++;
      return reply({ status: "running", started_at: checks < 3 ? "2026-12-23T09:05:00Z" : "2026-12-23T09:11:00Z" });
    }
    if (path === "/api/portfolio/pulse") {
      pulses++;
      return reply({ pulses: [{ holding_id: holding.id, ticker: holding.ticker, has_thesis: true, pulse_status: "intact" }] });
    }
    if (path === "/api/onboarding/state") return reply({ investor_profile: "thesis_driven", completed: true });
    if (path.endsWith("/decomposition")) return reply({ status: "pending", decomposition: null });
    if (path.endsWith("/conviction-log")) return reply({ entries: [], review_count: 0 });
    if (path.endsWith("/price-history")) return reply({ points: [] });
    if (path.endsWith("/health-check")) return reply(null);
    return reply([]);
  });
  await page.goto("/dashboard/positions/NOW?tab=thesis");
  const more = page.locator("summary").filter({ hasText: /^More$/ });
  const button = name => page.getByRole("button", { name });
  await more.click();
  await button("Check now").click();
  await button("Monitoring…").waitFor();
  await more.click();
  await button("Edit thesis").click();
  await page.getByRole("textbox").last().fill("Two quarters of declining renewals.");
  await button(/^Save/).first().click();
  await button("Edit thesis").waitFor();
  assert.equal(thesis.what_would_change_my_mind, "Two quarters of declining renewals.");
  await more.click();
  await button("Check now").click();
  await page.getByText(/An earlier check is still running/).waitFor();
  const afterEdit = pulses;
  await page.waitForTimeout(3200);
  assert.equal(pulses, afterEdit);
  await button("Check now").click();
  await button("Monitoring…").waitFor();
  assert.equal(checks, 3);
  assert.deepEqual(errors, []);
});

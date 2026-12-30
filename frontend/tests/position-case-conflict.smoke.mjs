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

test("a competing create or stale edit keeps the draft and never retries against the winner", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL });
  page.setDefaultTimeout(10000);
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const holding = {
    id: "one", ticker: "NOW", name: "ServiceNow", currency: "USD", quantity: 5,
    average_cost_basis: 90, current_value: 500, current_price: 100, portfolio_currency: "USD",
  };
  const original = {
    id: "case", holding_id: holding.id, status: "active", confidence: "medium", review_cadence_days: 90,
    why_own_it: "Customers keep spending.", what_would_change_my_mind: "Renewals fall below 90%.",
    created_at: "2026-12-23T09:00:00Z", updated_at: "2026-12-23T09:10:00.123456Z", source: "user", thesis_kind: "company",
  };
  const writes = [];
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
    if (path === "/api/theses/holding/one") return reply(writes.length ? [original] : []);
    if (path === "/api/theses" || req.method() === "PUT") {
      writes.push({ path, ...req.postDataJSON() });
      return route.fulfill({ status: 409, headers, json: { detail: "A current thesis already exists for this holding" } });
    }
    if (path === "/api/portfolio/pulse") return reply({ pulses: [] });
    if (path === "/api/onboarding/state") return reply({ investor_profile: "thesis_driven", completed: true });
    if (path.endsWith("/decomposition")) return reply({ status: "pending", decomposition: null });
    if (path.endsWith("/conviction-log")) return reply({ entries: [], review_count: 0 });
    if (path.endsWith("/price-history")) return reply({ points: [] });
    if (path.endsWith("/health-check")) return reply(null);
    return reply([]);
  });

  const draft = "Customers renew their subscriptions.";
  const inputs = page.getByRole("textbox");
  const button = name => page.getByRole("button", { name });
  const conflict = page.getByRole("alert").filter({ hasText: "Copy your draft" }).first();
  await page.goto("/dashboard/positions/NOW?edit=1");
  await inputs.first().fill(draft);
  await inputs.nth(1).fill("Renewals stay above 90%.");
  await inputs.last().fill("Renewals fall for two quarters.");
  await button("Keep my wording").click();
  await conflict.waitFor();
  assert.equal(await inputs.first().inputValue(), draft);
  assert.deepEqual(writes.map(row => row.path), ["/api/theses"]);

  await page.goto("/dashboard/positions/NOW?edit=1");
  await inputs.first().fill(draft);
  await button(/^Save/).first().click();
  await conflict.waitFor();
  await button(/^Changes/).click();
  await button(/^Reason/).click();
  assert.equal(await inputs.first().inputValue(), draft);
  assert.deepEqual(writes.map(row => row.path), ["/api/theses", "/api/theses/case"]);
  assert.equal(writes[1].expected_updated_at, original.updated_at);
});

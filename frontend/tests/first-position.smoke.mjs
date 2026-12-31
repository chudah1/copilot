import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try {
  ({ chromium } = createRequire(import.meta.url)("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

test("mobile: research without holdings, then save the largest uncovered import and see an incomplete check", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(12000);
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const saved = [];
  const now = new Date().toISOString();
  const visa = {
    id: "visa", name: "Visa", ticker: "V", current_value: 500, current_price: 100, quantity: 5,
    currency: "USD", average_cost_basis: 91, portfolio_currency: "USD", preferred_currency: "USD", last_updated_at: now,
  };
  let imported = false;
  await page.route("**/api/**", route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const headers = {
      "access-control-allow-origin": new URL(baseURL).origin,
      "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, OPTIONS",
      "access-control-allow-headers": "authorization, content-type",
    };
    const reply = json => route.fulfill({ headers, json });
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (path === "/api/auth/me") return reply({ id: "owner" });
    if (path === "/api/dashboard/overview") return reply({
      workspace: {
        investor_profile: null, summary_metrics: { holdings_count: 0, monitored_count: 0 }, top_decision: null,
        watchlist: [], blind_spots: [], recent_decisions: [], decision_memory: { resolved_count: 0, has_pattern: false },
      },
      command_center: { sections: [] }, pulse: { pulses: [], next_digest_at: null }, open_loops: [],
    });
    if (path === "/api/portfolio/holdings") return reply(imported ? [
      { ...visa, id: "small", ticker: "ONE", name: "Small", current_value: 20 },
      { ...visa, id: "covered", ticker: "TWO", name: "Covered", current_value: 800 }, visa,
    ] : []);
    if (path === "/api/portfolio/summary") return route.fulfill({ headers, status: 503, json: { detail: "Unavailable" } });
    if (path === "/api/theses/current") return reply(imported ? [{ holding_id: "covered", status: "active" }] : []);
    if (path === "/api/onboarding/state") return reply({ investor_profile: null });
    if (path === "/api/onboarding/context/visa") return reply({ ...visa, holding_id: "visa" });
    if (path === "/api/onboarding/synthesize") {
      saved.push(req.postDataJSON());
      return reply({ thesis_id: "new-case" });
    }
    if (path === "/api/theses/holding/visa") return reply([{
      id: "new-case", holding_id: "visa", status: "active", confidence: "medium", review_cadence_days: 90,
      why_own_it: saved[0]?.answer1, what_would_change_my_mind: saved[0]?.answer2,
      created_at: now, updated_at: now, source: "user", thesis_kind: "company",
    }]);
    if (path === "/api/monitoring/theses/new-case/coverage/passes") return reply([{
      triggered_by: "first_pulse", started_at: now, finished_at: now, payload: { status: "partial", event_ids: [], sources: {
        edgar_8k: { queried: true }, qualitative_market_data: { queried: true, details: { status: "partial", missing: ["alpha_vantage"] } },
      }, classification: { unavailable: 1, credits_exhausted: true, fallback: 0 } },
    }]);
    if (path === "/api/portfolio/pulse") return reply({ pulses: [] });
    if (path.endsWith("/decomposition")) return reply({ status: "pending", decomposition: null });
    if (path.endsWith("/check-in")) return reply({ claims: [], needs_review_count: 0 });
    if (path.endsWith("/conviction-log")) return reply({ entries: [], review_count: 0 });
    if (path.endsWith("/price-history")) return reply({ points: [] });
    if (path.endsWith("/health-check") || path.startsWith("/api/dashboard/") && !path.endsWith("/open-loops")) return reply(null);
    return reply([]);
  });

  await page.goto("/dashboard");
  const button = name => page.getByRole("button", { name, exact: true });
  await page.getByRole("radio", { name: "Ask a question" }).check();
  await button("Ask").waitFor();
  await page.getByRole("radio", { name: "Find a company" }).check();
  assert.equal(await page.getByRole("link", { name: "Add or import holdings" }).getAttribute("href"), "/connect");
  imported = true;
  await page.goto("/onboarding?source=import");
  await page.getByText(/^Visa ·/).waitFor();
  await page.getByRole("combobox").selectOption("hearsay_driven");
  await page.getByRole("textbox").fill("Card payment volume keeps growing.");
  await button("Continue").click();
  await button("Save reason").waitFor();
  await page.getByRole("textbox").fill("Volume falls two quarters in a row.");
  await button("Save reason").click();
  const first = page.locator("#first-evidence-check");
  await first.getByText("We only completed part of the check.").waitFor();
  assert.equal(saved.length, 1);
  assert.equal(saved[0].holding_id, "visa");
  assert.equal(saved[0].profile_choice, "hearsay_driven");
  assert.equal(saved[0].answer1, "Card payment volume keeps growing.");
  assert.equal(saved[0].answer2, "Volume falls two quarters in a row.");
  assert.equal(saved[0].complete_wizard, true);
  assert.match(await first.innerText(), /ran out of credits/);
  assert.match(await first.innerText(), /backup source for market data/);
  assert.doesNotMatch(await first.innerText(), /found nothing/);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
});

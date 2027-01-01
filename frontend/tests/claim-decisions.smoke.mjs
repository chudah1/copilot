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
const now = "2026-12-24T00:00:00Z";
const holding = {
  id: "one", ticker: "NOW", name: "ServiceNow", currency: "USD", quantity: 5, average_cost_basis: 90,
  current_value: 500, current_price: 100, portfolio_currency: "USD", preferred_currency: "USD", last_updated_at: now,
};
const thesis = {
  id: "case", holding_id: holding.id, status: "active", confidence: "high", review_cadence_days: 90,
  why_own_it: "Customers keep spending.", created_at: now, updated_at: now, source: "user", thesis_kind: "company",
};
const warning = {
  id: "event", thesis_id: thesis.id, holding_id: holding.id, claim_id: "growth", event_type: "metric_threshold",
  title: "Slower revenue growth", summary: "Organic revenue fell 6%.", severity: "thesis_breaking", verdict: "threatens",
  source_url: "https://example.com/results",
  calculation: {
    version: 1, condition: "I would exit if organic revenue falls more than 5%.",
    threshold: "5%", operator: ">", unit: "%", kind: "decrease", results: ["6"],
    inputs: [
      { metric: "revenue", period: "2026", quantity: "$98 million", quote: "2026 revenue was $98 million, including $4 million from acquisitions." },
      { metric: "acquisitions", period: "2026", quantity: "$4 million", quote: "2026 revenue was $98 million, including $4 million from acquisitions." },
      { metric: "revenue", period: "2025", quantity: "$100 million", quote: "2025 revenue was $100 million." },
    ],
    plan: {
      steps: [{ operation: "subtract", inputs: ["r1", "r2"] }, { operation: "change", inputs: ["s1", "r3"] }],
      outputs: ["s2"],
    },
  },
  created_at: now, review_action: null,
};

test("mobile review shows only challenged assumptions, offers a dismissal check, and saves the exact evidence", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
  await page.route("**/*", route => new URL(route.request().url()).origin === new URL(baseURL).origin
    ? route.continue() : route.abort());
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const submissions = [];
  const second = { ...holding, id: "two", ticker: "V", name: "Visa" };
  let removed = false;
  const errors = [];
  page.setDefaultTimeout(10000);
  page.on("pageerror", error => errors.push(error.stack));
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
    if (path === "/api/auth/me") return reply({ id: "test-user" });
    if (path === "/api/portfolio/holdings") return reply([holding, second]);
    if (path === "/api/onboarding/context/two") return removed
      ? route.fulfill({ status: 404, headers, json: { detail: "Holding not found" } })
      : reply({ ...second, holding_id: "two" });
    if (path === "/api/monitoring/theses/case/coverage/passes") return reply([{
      triggered_by: "monitoring_run", finished_at: new Date().toISOString(),
      payload: { status: "complete", event_ids: ["event"], sources: { edgar_8k: { queried: true } },
        classification: { fallback: 1, unavailable: 0, credits_exhausted: true } },
    }]);
    if (path === "/api/theses/holding/one") return reply([thesis]);
    if (path === "/api/onboarding/state") return reply({ investor_profile: "thesis_driven", completed: true });
    if (path === "/api/monitoring/holdings/one/events") return reply([warning]);
    if (path === "/api/monitoring/events/event") return reply({ ...warning, review_action: "weakened" });
    if (path === "/api/monitoring/events/unverified") return reply({ ...warning, id: "unverified", severity: "warning" });
    if (path === "/api/theses/case/decomposition") return reply({ status: "pending", decomposition: null });
    if (path === "/api/portfolio/pulse") return reply({ pulses: [{
      holding_id: holding.id, ticker: holding.ticker, pulse_basis: "evidence", pulse_status: submissions.length ? "intact" : "review",
      last_checked_at: new Date().toISOString(),
      unresolved_event_count: submissions.length ? 0 : 1, has_thesis: true,
    }, {
      holding_id: second.id, ticker: second.ticker, pulse_basis: "missing_case", pulse_status: "review",
      unresolved_event_count: 0, has_thesis: false,
    }] });
    if (path === "/api/quarterly-review/patterns") return reply({ patterns: [
      { kind: "attention", hits: 2, instances: 4 }, { kind: "exit", hits: 1, instances: 3 },
    ] });
    if (path === "/api/theses/case/check-in") return reply({
      thesis_id: thesis.id, thesis_confidence: "high", needs_review_count: submissions.length ? 0 : 1,
      claims: submissions.length ? [] : [{
        claim_id: "growth", label: "Revenue growth stays above 20%.", status: "holds", needs_review: true,
        prior_decision: {
          decided_at: "2026-03-01", verdict: "holds", resolved_at: "2026-06-01", later_warning: null,
          conditions: [{ metric: "revenue_growth_yoy", operator: ">=", threshold: 0.2, value_now: 0.21, held: true }],
        },
        threatens: [warning], supports: [], neutral: [],
      }, {
        claim_id: "unrelated", label: "A separate assumption", needs_review: false,
        supports: [{ ...warning, verdict: "supports" }], threatens: [], neutral: [],
      }],
    });
    if (path === "/api/theses/case/claim-reviews" || path.endsWith("/review")) {
      submissions.push(req.postDataJSON());
      return reply({ session_id: "test", thesis_status: "active", thesis_confidence: "medium" });
    }
    if (path.endsWith("/conviction-log")) return reply({ entries: [], review_count: submissions.length });
    if (path.endsWith("/price-history")) return reply({ points: [] });
    if (path.endsWith("/health-check")) return reply(null);
    return reply([]);
  });
  await page.goto("/dashboard/positions/NOW?tab=monitoring");
  await page.getByText(/A backup model reviewed some evidence/).waitFor();
  await page.getByText(/^Sources ·/).click();
  await page.getByText("SEC company filings (8-K)").waitFor();
  const button = name => page.getByRole("button", { name });
  await button(/Review evidence/).click();
  const disclosure = page.getByText("How we calculated this", { exact: true });
  await disclosure.focus();
  await disclosure.press("Enter");
  await page.getByText("Change from $100 million to ($98 million − $4 million)").waitFor();
  await page.getByText("Decrease: 6% · above 5%").waitFor();
  assert.equal(await page.getByText(warning.calculation.inputs[0].quote, { exact: true }).count(), 1);
  assert.equal(await page.locator('a[href="https://example.com/results"]:visible').count(), 1);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.getByText(/revenue growth was 21%/).waitFor();
  assert.equal(await page.getByText(/separate assumption/).count(), 0);
  await button("Mark as not relevant").click();
  await page.getByText(/After 2 of 4 past dismissals/).waitFor();
  await button("Keep for review").click();
  assert.equal(submissions.length, 0);
  await button("No, this breaks it").click();
  await button(/Check answers/).click();
  await button(/Mark the thesis broken/).click();
  await page.getByText(/missed your limit in 1 of 3/).waitFor();
  await button(/Back to evidence/).click();
  await button("Lower my confidence").click();
  await button(/Check answers/).click();
  await page.getByText(/from high to medium/).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await button("Save decision").click();
  await page.getByText("Decision saved.").first().waitFor();
  await page.getByRole("heading", { name: "Nothing new needs your decision." }).waitFor();
  assert.equal(await button("Save decision").count(), 0);
  assert.deepEqual(submissions, [{
    decisions: [{ claim_id: "growth", evidence_ids: ["event"], status: "weakened" }], thesis_action: null, notes: null,
  }]);
  await page.getByRole("link", { name: "Write my reason for V" }).click();
  await page.getByText(/Visa · /).waitFor();
  assert.equal(await page.getByRole("textbox").inputValue(), "");
  assert.equal(new URL(page.url()).searchParams.get("holding_id"), "two");
  removed = true;
  await page.reload();
  await page.getByText(/We couldn’t open this position/).waitFor();
  assert.equal(await page.getByRole("textbox").count(), 0);
  await page.goto("/dashboard/positions/NOW?tab=monitoring&event=event");
  await page.getByText("You have already reviewed this evidence.").waitFor();
  await disclosure.click();
  await page.getByText("Decrease: 6% · above 5%").waitFor();
  assert.equal(await page.locator('a[href="https://example.com/results"]:visible').count(), 1);
  await page.goto("/dashboard/positions/NOW?tab=monitoring&event=unverified");
  await page.getByText(/No decision is required for this item/).waitFor();
  assert.equal(await disclosure.count(), 0);
  assert.deepEqual(errors, []);
});

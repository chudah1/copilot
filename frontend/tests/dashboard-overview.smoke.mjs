import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

let chromium;
try {
  ({ chromium } = createRequire(import.meta.url)("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

test("the dashboard and review menu share one snapshot per load, retry and return after a dismissal", {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
}, async t => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const baseURL = process.env.PENKEEP_PREVIEW_URL ?? "http://127.0.0.1:3000";
  const page = await browser.newPage({ baseURL });
  await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
  await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));

  const visa = { id: "visa", ticker: "V", name: "Visa", quantity: 5, current_value: 500, average_cost_basis: 85, currency: "USD" };
  const holdings = [visa, { ...visa, id: "now", ticker: "NOW", name: "ServiceNow" }];
  const review = {
    holding_id: visa.id, ticker: visa.ticker, name: visa.name, pulse_status: "review",
    pulse_basis: "evidence", has_thesis: true, unresolved_event_count: 1,
  };
  const loop = {
    loop_key: "claim:now", ticker: "NOW", holding_id: "now", title: "Renewals fell.", detail: "Check how renewals changed.",
    cta_label: "Revisit NOW", cta_href: "/dashboard/positions/NOW",
  };
  const digest = {
    id: "weekly", period_start: "2026-08-01", period_end: "2026-08-08", reviewed_at: "2026-08-09",
    status: "ready", content: { headline: "Weekly snapshot", open_loops: [loop] },
  };
  const overview = "/api/dashboard/overview";
  const reads = [];
  let retry = false;
  let hidden = false;
  await page.route("**/api/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const headers = {
      "access-control-allow-origin": new URL(baseURL).origin, "access-control-allow-credentials": "true",
      "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "authorization, content-type",
    };
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    const reply = (json, status = 200) => route.fulfill({ json, status, headers });
    if ([overview, "/api/dashboard/workspace", "/api/dashboard/command-center", "/api/portfolio/pulse", "/api/dashboard/open-loops"].includes(path)) {
      reads.push(path);
    }
    if (path === "/api/auth/me") return reply({ id: "owner" });
    if (path === "/api/portfolio/holdings") return retry ? reply(holdings) : reply({ detail: "Unavailable" }, 503);
    if (path === "/api/portfolio/pulse") return reply({ pulses: [] });
    if (path === "/api/digests") return reply([digest]);
    if (path === "/api/digests/weekly") return reply(digest);
    if (path === "/api/dashboard/open-loops/dismiss") hidden = request.postDataJSON().loop_key === loop.loop_key;
    const openLoops = retry && !hidden ? [loop] : [];
    if (path === "/api/dashboard/open-loops") return reply(openLoops);
    if (path === overview) return reply({
      workspace: {
        investor_profile: "thesis_driven", top_decision: null, watchlist: [], blind_spots: [], recent_decisions: [],
        summary_metrics: { holdings_count: 2, monitored_count: 2 },
        decision_memory: { resolved_count: 0, has_pattern: false, open_followups_count: openLoops.length },
      },
      command_center: { sections: retry ? [{
        kind: "needs_review", items: [{ holding: visa, primary_cta_href: "/dashboard/positions/V" }],
      }] : [] },
      pulse: { pulses: retry ? [review] : [], next_digest_at: null },
      open_loops: openLoops,
    });
    if (["/api/dashboard/coach-memory", "/api/portfolio/summary", "/api/quarterly-review/current"].includes(path)) return reply(null);
    return reply([]);
  });

  await page.goto("/dashboard");
  const nav = page.getByRole("navigation", { name: "Main" });
  await nav.getByRole("button", { name: "Review: No updates to review" }).waitFor();
  const reload = page.getByRole("button", { name: "Retry load" });
  await reload.waitFor();
  assert.deepEqual(reads, [overview]);

  retry = true;
  await reload.click();
  await nav.getByRole("button", { name: "Review: 1 position with updates" }).waitFor();
  await page.getByText("Monitoring 2 of 2 positions").waitFor();
  await page.getByRole("heading", { name: "V has new evidence to review." }).waitFor();
  await page.getByText("1 more task").click();
  await page.getByText(loop.detail).waitFor();
  assert.deepEqual(reads, [overview, overview]);

  await nav.getByRole("link", { name: "Digests" }).click();
  await page.getByRole("link", { name: /Weekly snapshot/ }).click();
  await nav.getByRole("button", { name: "Review: No updates to review" }).waitFor();
  await page.getByRole("button", { name: "Hide NOW follow-up for a week" }).click();
  await page.getByText("No actions are waiting from this digest.").waitFor();
  assert.ok(hidden);
  assert.ok(reads.includes("/api/portfolio/pulse"));
  assert.ok(reads.includes("/api/dashboard/open-loops"));
  assert.equal(reads.filter(path => path === overview).length, 2);
  const beforeReturn = reads.length;
  await nav.getByRole("link", { name: "Portfolio" }).click();
  await nav.getByRole("button", { name: "Review: 1 position with updates" }).waitFor();
  await page.getByRole("heading", { name: "V has new evidence to review." }).waitFor();
  assert.deepEqual(reads.slice(beforeReturn), [overview]);
  assert.equal(await page.getByText(loop.detail).count(), 0);
  assert.deepEqual(errors, []);
});

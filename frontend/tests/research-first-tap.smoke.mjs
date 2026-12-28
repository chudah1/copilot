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

const options = { skip: !chromium && "Install Playwright and Chromium to run this browser smoke test" };
test("mobile Research accepts the first tap and retains a question typed before hydration",
  options, t => checkEarlyInput(t, "question"));
test("mobile Research retains a question typed in the main search before hydration",
  options, t => checkEarlyInput(t, "search"));

async function checkEarlyInput(t, mode) {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  const page = await browser.newPage({ baseURL, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  page.setDefaultTimeout(8000);
  const question = "How does Apple earn fees from private-shop-782?";
  const explanation = "Apple earns a commission on qualifying App Store payments.";
  const submissions = [];
  const urls = [];
  const origin = new URL(baseURL).origin;
  let release;
  const scripts = new Promise(resolve => { release = resolve; });
  t.after(async () => {
    release();
    await browser.close();
  });
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    urls.push(url.href);
    if (url.pathname.startsWith("/api/")) {
      const headers = {
        "access-control-allow-origin": origin,
        "access-control-allow-credentials": "true",
        "access-control-allow-methods": "GET, POST, OPTIONS",
        "access-control-allow-headers": "authorization, content-type",
      };
      if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      if (url.pathname === "/api/research/ideas/explore" && request.method() === "POST") {
        submissions.push(request.postDataJSON());
        return route.fulfill({ headers, json: {
          question, explanation, title: "How App Store fees work", mode: "generated",
          counterpoint: "Developers can reach customers in other ways.",
          companies: [{ ticker: "AAPL", name: "Apple Inc.", role: "App distribution",
            connection: "Apple distributes apps.", check: "How much revenue comes from services?" }],
        } });
      }
      return route.fulfill({ status: 404, headers, json: {} });
    }
    if (url.origin !== origin) return route.abort();
    if (request.resourceType() === "script") await scripts;
    return route.continue();
  });

  // Withhold the app bundle, not the HTML or CSS. A normal page.goto waits
  // until the browser has already missed the window where the first tap fails.
  await page.goto("/research", { waitUntil: "commit" });
  const ask = page.getByText("Ask a question", { exact: true });
  const search = page.getByRole("combobox", { name: /company or ticker/ });
  const field = mode === "search" ? search : page.getByRole("textbox", { name: "Your question" });
  if (mode === "question") {
    await ask.tap();
    await field.waitFor({ timeout: 1800 });
    await page.getByText("Find a company", { exact: true }).tap();
    await search.waitFor();
    await ask.tap();
  }
  await field.fill(question);
  assert.deepEqual(submissions, []);

  release();
  await page.waitForLoadState("load");
  const submit = page.getByRole("button", { name: "Ask", exact: true });
  await submit.waitFor();
  assert.equal(await field.inputValue(), question);
  await submit.tap();
  await page.getByText(explanation, { exact: true }).waitFor();
  assert.deepEqual(submissions, [{ question }]);
  assert.doesNotMatch([...urls, page.url()].join(" "), /private-shop-782/);
}

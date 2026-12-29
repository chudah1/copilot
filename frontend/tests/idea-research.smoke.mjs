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
const archive = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/0000000001-26-000001-index.htm";
const filing = { url: archive, filed_at: "2026-05-01", period_end: "2026-03-31" };
const report = {
  period: "ttm", as_of: "2026-05-31", period_end: filing.period_end, filed_at: filing.filed_at, source_url: filing.url,
  history: [2024, 2025].map((year, i) => ({
    period_start: year + "-01-01", period_end: year + "-12-31", revenue: [30_000_000, 36_000_000][i],
    revenue_tag: "Revenues", revenue_label: "Revenue",
    source: { period_end: year + "-12-31", filed_at: "2026-02-01", url: archive },
  })),
  metrics: [
    { key: "revenue", label: "Sales", unit: "USD", value: 42_000_000, sources: [filing] },
    { key: "revenue_growth", label: "Sales growth", unit: "percent", value: 13.7, sources: [filing] },
  ],
};

const browserTest = {
  skip: !chromium && "Install Playwright and Chromium to run this browser smoke test",
};

async function ideaBrowser(t, answer = idea, initialSaved) {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH });
  t.after(() => browser.close());
  const submissions = [];
  const searches = [];
  const saves = [];
  const reports = new Set();
  let saved = initialSaved;

  async function openIdeas(signedIn, lookup) {
    const page = await browser.newPage({ baseURL, viewport: { width: 375, height: 812 } });
    if (signedIn) {
      await page.context().addCookies([{ name: "access_token", value: "test-session", url: baseURL }]);
      await page.addInitScript(() => localStorage.setItem("penkeep_access_token", "test-session"));
    }
    await page.route("**/api/**", route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const headers = {
        "access-control-allow-origin": new URL(baseURL).origin,
        "access-control-allow-credentials": "true",
        "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
        "access-control-allow-headers": "authorization, content-type",
      };
      const reply = (json, status = 200) => route.fulfill({ status, headers, json });
      if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
      if (path === "/api/auth/me" && signedIn) return reply({ id: "test-user" });
      if (path === "/api/portfolio/holdings" || path === "/api/theses/current") return reply([]);
      if (path === "/api/research/following") return reply([]);
      if (path === "/api/research/search" && request.method() === "POST" && lookup) {
        const body = request.postDataJSON();
        searches.push(body);
        return Promise.resolve(lookup(body.query, body.directory_only)).then(reply);
      }
      if (path === "/api/research/ideas/explore" && request.method() === "POST") {
        const body = request.postDataJSON();
        submissions.push(body);
        return reply({ ...answer, question: body.question });
      }
      if (path === "/api/research/ideas" && request.method() === "POST") {
        saves.push({ body: request.postDataJSON(), auth: request.headers().authorization });
        saved ??= { id, idea: saves.at(-1).body.idea, created_at: "2026-06-01T12:00:00Z" };
        return reply(saved);
      }
      if (path === "/api/research/ideas") return reply(saved ? [saved] : []);
      if (path === `/api/research/ideas/${id}/follow` && request.method() === "DELETE") {
        saved = { ...saved, unverified_tickers: undefined, tracks: [] };
        return reply(saved);
      }
      if (path === `/api/research/ideas/${id}` && saved) return reply(saved);
      if (path.endsWith("/profile")) return reply(null);
      if (path.startsWith("/api/research/companies/")) reports.add(path);
      const first = answer.companies[0];
      if (path === `/api/research/companies/${first.ticker}`) return reply({
        ...report, ticker: first.ticker, company_name: first.name, status: "available",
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
  return { openIdeas, submissions, searches, saves, reports };
}

test("a paused follow hides mismatched figures and can be stopped without deleting the idea", browserTest, async t => {
  const answer = { ...idea, mode: "generated", receipt: "test", companies: [{ ...idea.companies[0], cik: "2" }] };
  const { openIdeas } = await ideaBrowser(t, answer, {
    id, idea: answer, created_at: "2026-06-01T12:00:00Z", tracks: [], unverified_tickers: ["V"],
  });
  const page = await openIdeas(true);
  page.setDefaultTimeout(6000);
  await page.goto("/research/ideas?id=" + id);
  await page.getByText(/Checks paused for V/).waitFor();
  await page.getByText(/couldn’t match the latest filings/).waitFor();
  assert.equal(await page.getByRole("link", { name: "Open company report" }).count(), 0);
  await page.getByRole("button", { name: "Manage follow" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Stop following" }).click();
  await dialog.getByRole("button", { name: "Stop following" }).click();
  await page.getByText("Stopped following. Your idea is still saved.").waitFor();
  assert.equal(await page.getByText(/Checks paused/).count(), 0);
});

test("a dated news answer cites sources, rechecks on demand and never overwrites the first snapshot", browserTest, async t => {
  const question = "Why is everyone suddenly interested in nuclear energy?";
  const source = { title: "Power demand and new reactor projects", url: "https://www.energy.gov/example" };
  const answer = {
    ...idea, question, mode: "web", checked_on: "2026-06-01", title: "New reactor projects", receipt: "web.receipt",
    explanation: "Power demand has grown.", companies: [{ ...idea.companies[0], ticker: "CEG", name: "Constellation" }],
    sources: [source, { title: "Grid constraints", url: "https://www.eia.gov/example" }],
  };
  const { openIdeas, submissions, saves } = await ideaBrowser(t, answer);
  const page = await openIdeas(true);
  page.setDefaultTimeout(8000);
  const ask = () => page.getByRole("button", { name: question }).click();
  const sources = page.getByRole("list", { name: "Sources for this answer" });
  const verify = async () => {
    await page.getByText(/Checked 1 Jun 2026/).first().waitFor();
    const link = sources.getByRole("link", { name: /energy.gov Power demand/ });
    assert.equal(await link.getAttribute("href"), source.url);
    assert.equal(await link.getAttribute("rel"), "noopener noreferrer");
    assert.equal(await sources.getByRole("link").count(), 2);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  await ask();
  await verify();
  await page.getByRole("button", { name: "Save idea", exact: true }).click();
  await page.waitForURL(url => url.searchParams.get("id") === id);
  await verify();
  assert.deepEqual(saves[0].body, { idea: answer });
  await page.getByRole("link", { name: "New idea" }).click();
  answer.checked_on = "2026-06-02";
  answer.explanation = "The utility has announced a new project.";
  await ask();
  await page.getByText(answer.explanation).waitFor();
  assert.deepEqual(submissions, [{ question }, { question }]);
  await page.getByRole("button", { name: "Save idea", exact: true }).click();
  await page.getByText(/You saved a different answer/).waitFor();
  await page.getByText(answer.explanation).waitFor();
  assert.ok(new URL(page.url()).searchParams.has("draft"));
  await page.getByRole("button", { name: "Follow idea" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Start following" }).click();
  await dialog.getByText(/You saved a different answer/).waitFor();
  await dialog.getByRole("link", { name: "Open saved answer" }).click();
  await verify();
  await page.getByText("Power demand has grown.").waitFor();
  assert.equal(submissions.length, 2);
});

test("financial answers show SEC citations and malformed links leave the question editable", browserTest, async t => {
  const question = "What was Apple’s latest annual revenue?";
  const answer = {
    ...idea, question, mode: "filing", checked_on: "2026-06-01", title: "Apple’s annual revenue",
    explanation: "Apple reported $42M in revenue for the year to 31 December 2025.",
    companies: [{ ...idea.companies[0], ticker: "AAPL", name: "Apple" }],
    sources: [{ title: "Apple annual report", url: "https://www.sec.gov.example.org/fake" }],
  };
  const { openIdeas } = await ideaBrowser(t, answer);
  const page = await openIdeas(false);
  page.setDefaultTimeout(8000);
  await page.getByRole("button", { name: question }).click();
  await page.getByRole("alert").filter({ hasText: "check the sources" }).waitFor();
  const field = page.getByRole("textbox", { name: "Your question" });
  assert.equal(await field.inputValue(), question);
  answer.sources[0].url = archive;
  await field.press("Enter");
  await page.getByText(answer.explanation).waitFor();
  await page.getByRole("heading", { name: "What this measures" }).waitFor();
  assert.equal(await page.getByRole("link", { name: /sec.gov Apple annual report/ }).getAttribute("href"), archive);
});

test("a closing price shows its date and source and preserves its receipt when saved", browserTest, async t => {
  const answer = {
    ...idea, question: "What was Apple's last closing price?", title: "Apple closing price",
    mode: "market", checked_on: "2026-06-01", receipt: "opaque.market-receipt",
    explanation: "AAPL closed at $123.45 on 29 May 2026.", counterpoint: "This is not a live price.",
    companies: [{ ...idea.companies[0], ticker: "AAPL", name: "Apple" }],
    sources: [{ title: "Daily prices", url: "https://www.alphavantage.co/documentation/#dailyadj" }],
  };
  const { openIdeas, saves } = await ideaBrowser(t, answer);
  const page = await openIdeas(true);
  page.setDefaultTimeout(8000);
  const field = page.getByRole("textbox", { name: "Your question" });
  await field.fill(answer.question);
  await field.press("Enter");
  await page.getByText("Last reported close · Checked 1 Jun 2026").waitFor();
  await page.getByText(answer.explanation).waitFor();
  assert.equal(await page.getByRole("link", { name: /alphavantage.co Daily prices/ }).getAttribute("href"), answer.sources[0].url);
  await page.getByRole("button", { name: "Save idea", exact: true }).click();
  await page.waitForURL(url => url.searchParams.get("id") === id);
  await page.getByText(answer.explanation).waitFor();
  assert.deepEqual(saves[0].body, { idea: answer });
  assert.doesNotMatch(page.url(), /receipt/);
});

test("a typed company question survives reload and save without a second company", browserTest, async t => {
  const answer = {
    question: "How does Apple make money from its services?",
    title: "How Apple earns service fees",
    explanation: "Apple earns fees when customers buy apps and pay for subscriptions.",
    counterpoint: "Developers can reach customers through other channels.",
    mode: "generated", receipt: "signed.outline",
    companies: [{
      ticker: "AAPL", name: "Apple Inc.", cik: "1", role: "App distribution",
      connection: "Developers sell apps through the App Store.", check: "How much revenue comes from services?",
    }],
  };
  const { openIdeas, submissions, saves, reports } = await ideaBrowser(t, answer);
  const page = await openIdeas(true);
  const field = page.getByRole("textbox");
  await field.fill(answer.question);
  await field.press("Enter");

  async function checkAnswer() {
    await page.getByText(answer.explanation).waitFor();
    await page.locator('a[href="/research/AAPL"]').first().waitFor();
    await page.getByText("$42M", { exact: true }).first().waitFor();
    assert.equal(await page.locator('a[href*="compare="]').count(), 0);
    assert.deepEqual([...reports], ["/api/research/companies/AAPL"]);
    assert.deepEqual(submissions, [{ question: answer.question }]);
  }
  await checkAnswer();
  await page.getByRole("button", { name: "Refine question" }).click();
  await field.press("Enter");
  await field.waitFor({ state: "hidden", timeout: 2500 });
  assert.deepEqual(submissions, [{ question: answer.question }]);
  await page.reload();
  await checkAnswer();
  await page.getByRole("button", { name: "Save idea", exact: true }).click();
  await page.waitForURL(url => url.searchParams.get("id") === id, { timeout: 8000 });
  await page.getByRole("button", { name: "Remove idea" }).waitFor({ timeout: 8000 });
  assert.deepEqual(saves, [{ body: { idea: answer }, auth: "Bearer test-session" }]);
  await page.reload();
  await checkAnswer();

  await page.getByRole("button", { name: "Follow idea" }).click();
  const dialog = page.getByRole("dialog", { name: "Follow this idea" });
  await dialog.getByLabel("Figure for Apple Inc.").waitFor({ timeout: 8000 });
  assert.equal(await dialog.getByRole("combobox").count(), 1);
  assert.equal(await dialog.getByRole("button", { name: "Start following" }).isEnabled(), true);
  await dialog.getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: "Refine question" }).click();
  const refined = "How does Apple earn App Store fees?";
  await field.fill(refined);
  await field.press("Enter");
  await page.waitForURL(url => url.searchParams.has("draft"), { timeout: 8000 });
  await page.locator("p").filter({ hasText: refined }).waitFor({ timeout: 8000 });
  await page.goBack();
  await page.getByText(answer.question, { exact: true }).waitFor({ timeout: 8000 });
  assert.deepEqual(submissions, [{ question: answer.question }, { question: refined }]);
});

test("an unsuccessful question keeps the wording and can be corrected in place", browserTest, async t => {
  const { openIdeas, submissions } = await ideaBrowser(t);
  const page = await openIdeas(false);
  const message = "We couldn’t verify the company against SEC records. Try its full name or US ticker.";
  await page.route("**/api/research/ideas/explore", route => {
    if (route.request().method() !== "POST") return route.fallback();
    return route.fulfill({ status: 422, json: { detail: message }, headers: {
      "access-control-allow-origin": new URL(baseURL).origin,
      "access-control-allow-credentials": "true",
    } });
  });
  const field = page.getByRole("textbox", { name: "Your question" });
  const original = "Who makes money from XYZ payments?";
  await field.fill(original);
  await field.press("Enter");
  await page.getByRole("alert").filter({ hasText: message }).waitFor({ timeout: 8000 });
  assert.equal(await field.inputValue(), original);
  await page.unroute("**/api/research/ideas/explore");
  await field.fill(example);
  await field.press("Enter");
  await page.getByText(idea.explanation).waitFor({ timeout: 8000 });
  assert.deepEqual(submissions, [{ question: example }]);
});

test("the default Research lookup sends questions privately, not to ticker search", browserTest, async t => {
  const { openIdeas, submissions, searches } = await ideaBrowser(t);
  const page = await openIdeas(false, () => ({
    matches: [{ ticker: "V", name: "Visa Inc.", exchange: "NYSE" }], exact_ticker: "V",
  }));
  const urls = [];
  page.on("request", req => urls.push(req.url()));
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill("Will Apple");
  await page.getByRole("button", { name: "Ask", exact: true }).waitFor();
  await page.waitForTimeout(350); // Pause longer than the company lookup debounce.
  await input.fill(example);
  await input.press("Enter");
  await page.getByText(idea.explanation).waitFor({ timeout: 8000 });
  assert.deepEqual(submissions, [{ question: example }]);
  await page.goto("/research");
  await input.fill(example);
  await input.press("Enter");
  await page.getByText(idea.explanation).waitFor({ timeout: 8000 });
  assert.deepEqual(submissions, [{ question: example }], "Reopening the same question should reuse its tab draft");
  assert.ok(!urls.some(url => url.includes("/portfolio/search") || url.includes("/research/search") || decodeURIComponent(url).includes(example)));
  await page.goto("/research");
  await input.fill("Visa");
  await input.press("Enter");
  await page.waitForURL(url => url.pathname === "/research/V", { timeout: 8000 });
  assert.deepEqual(searches, [{ query: "Visa" }]);
  assert.deepEqual(submissions, [{ question: example }]);
});

test("an ambiguous company name waits for a choice even when Enter beats autocomplete", browserTest, async t => {
  const matches = [
    { ticker: "BRK-A", name: "Berkshire Hathaway Inc.", exchange: "" },
    { ticker: "BRK-B", name: "Berkshire Hathaway Inc.", exchange: "" },
  ];
  const { openIdeas, searches, reports } = await ideaBrowser(t, { ...idea, companies: [matches[1]] });
  const page = await openIdeas(false, () => ({ matches, exact_ticker: null }));
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill("Berkshire Hathaway");
  await input.press("Enter");
  await page.getByRole("option", { name: /BRK-B/ }).waitFor();
  await page.getByText("Choose a listing to continue.").waitFor();
  await input.press("Enter");
  assert.deepEqual(searches, [{ query: "Berkshire Hathaway", directory_only: true }]);
  assert.equal(new URL(page.url()).pathname, "/research");
  assert.equal(reports.size, 0);
  await input.press("ArrowDown");
  await input.press("ArrowDown");
  await input.press("Enter");
  await page.waitForURL(url => url.pathname === "/research/BRK-B");
  assert.ok(!reports.has("/api/research/companies/BRK-A"));
});

const eaton = { ticker: "ETN", name: "Eaton Corporation plc", exchange: "NYSE" };
const eatonSearch = { matches: [eaton], exact_ticker: eaton.ticker };

test("Enter opens an exact company match outside the example list", browserTest, async t => {
  const { openIdeas, searches, submissions } = await ideaBrowser(t, { ...idea, companies: [eaton] });
  const page = await openIdeas(false, () => eatonSearch);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill(eaton.name);
  await input.press("Enter");
  await page.waitForURL(url => url.pathname === "/research/ETN", { timeout: 8000 });
  assert.deepEqual(searches, [{ query: eaton.name, directory_only: true }]);
  assert.deepEqual(submissions, []);
});

test("a late exact company match cannot open a report over a new question", browserTest, async t => {
  const { openIdeas, searches, submissions, reports } = await ideaBrowser(t);
  const pending = Promise.withResolvers();
  const page = await openIdeas(false, () => pending.promise);
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  const started = page.waitForRequest(req => req.method() === "POST" && new URL(req.url()).pathname === "/api/research/search");
  await input.fill(eaton.name);
  await input.press("Enter");
  const request = await started;
  await input.fill(example);
  pending.resolve(eatonSearch);
  const response = await request.response();
  await response?.finished(); // Aborted requests are safe too.
  await input.press("Enter");
  await page.getByText(idea.explanation).waitFor();
  assert.deepEqual(searches, [{ query: eaton.name, directory_only: true }]);
  assert.deepEqual(submissions, [{ question: example }]);
  assert.ok(!reports.has("/api/research/companies/ETN"));
});

test("a question replaces a highlighted listing and links to the issuer's current name", browserTest, async t => {
  const question = "Tell me how TASER International makes money";
  const company = {
    ticker: "AXON", name: "Axon Enterprise, Inc.", role: "Equipment supplier",
    connection: "Axon was formerly TASER International.", check: "Check equipment sales.",
  };
  const answer = {
    question, mode: "generated", receipt: "test", title: "Axon's business", companies: [company],
    explanation: "Axon sells equipment and software.", counterpoint: "Contract timing affects sales.",
  };
  const { openIdeas, searches, submissions, reports } = await ideaBrowser(t, answer);
  const matches = ["WSO", "WSO-B"].map(ticker => ({ ticker, name: "Watsco Inc.", exchange: "NYSE" }));
  const page = await openIdeas(false, () => ({ matches, exact_ticker: null }));
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill("Watsco Inc");
  await page.getByRole("option", { name: /WSO-B/ }).waitFor();
  await input.press("ArrowDown");
  await page.getByRole("option", { name: /WSO/, selected: true }).waitFor();
  await input.fill(question);
  await input.press("Enter");
  await page.getByRole("heading", { name: company.name }).waitFor();
  assert.equal(await page.getByRole("link", { name: "Open company report" }).getAttribute("href"), "/research/AXON");
  assert.deepEqual(searches, [{ query: "Watsco Inc", directory_only: true }]);
  assert.deepEqual(submissions, [{ question }]);
  for (const { ticker } of matches) assert.ok(!reports.has("/api/research/companies/" + ticker));
});

test("unfamiliar phrasing can be asked without sending it to a listing provider", browserTest, async t => {
  const { openIdeas, submissions, searches } = await ideaBrowser(t);
  const page = await openIdeas(false, () => ({ matches: [], exact_ticker: null }));
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  const query = "Retail margins by division";
  await input.fill(query);
  await input.press("Enter");
  await page.getByRole("button", { name: /Search more listings/ }).waitFor();
  assert.deepEqual(searches, [{ query, directory_only: true }]);
  assert.deepEqual(submissions, []);
  await page.getByRole("button", { name: "Ask as a question" }).press("Enter");
  await page.getByText(idea.explanation).waitFor();
  assert.deepEqual(submissions, [{ question: query }]);
  assert.equal(searches.length, 1);
  assert.ok(!decodeURIComponent(page.url()).includes(query));
});

test("long free text is askable but never triggers company search", browserTest, async t => {
  const { openIdeas, submissions, searches } = await ideaBrowser(t);
  const page = await openIdeas(false, () => ({ matches: [], exact_ticker: null }));
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const query = "Retail margins for a grocery chain that builds regional warehouses instead of relying on a nationwide distribution partner";
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill(query);
  await input.press("Enter");
  assert.deepEqual(submissions, []);
  await page.getByRole("button", { name: "Ask as a question" }).click();
  await page.getByText(idea.explanation).waitFor();
  assert.deepEqual(submissions, [{ question: query }]);
  assert.deepEqual(searches, []);
});

test("international company names can be sent to broader search explicitly", browserTest, async t => {
  const { openIdeas, submissions, searches } = await ideaBrowser(t);
  const company = { ticker: "0700.HK", name: "Tencent Holdings", exchange: "HK" };
  const page = await openIdeas(false, (_, directoryOnly) => ({
    matches: directoryOnly ? [] : [company], exact_ticker: null,
  }));
  page.setDefaultTimeout(8000);
  await page.goto("/research");
  const input = page.getByRole("combobox", { name: /company or ticker/ });
  await input.fill(company.name);
  await page.getByRole("button", { name: /Search more listings/ }).click();
  await page.getByRole("option", { name: /0700.HK/ }).click();
  await page.waitForURL(url => url.pathname === "/research/0700.HK");
  assert.deepEqual(searches, [{ query: company.name, directory_only: true }, { query: company.name }]);
  assert.deepEqual(submissions, []);
});

test("mobile idea research stays private, survives a report visit, and can be saved and reopened", browserTest, async t => {
  const { openIdeas, submissions, saves } = await ideaBrowser(t);
  const guest = await openIdeas(false);
  const question = "How does the card fee at my private-shop-782 work?";
  await guest.getByRole("textbox", { name: "Your question" }).fill(question);
  await guest.getByRole("button", { name: "Ask", exact: true }).click();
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
  const preview = guest.getByRole("button", { name: "Try an example update" });
  const updates = [];
  const watch = request => {
    if (new URL(request.url()).pathname.startsWith("/api/")) updates.push(request.method() + " " + request.url());
  };
  await guest.getByText("No comparable sales figure available.").waitFor();
  guest.on("request", watch);
  await preview.click();
  const dialog = guest.getByRole("dialog", { name: "Annual revenue rose 20%" });
  await dialog.waitFor();
  for (const part of ["Visa", "$30M", "$36M", "31 Dec 2024", "31 Dec 2025", idea.companies[0].check]) {
    await dialog.getByText(part).waitFor();
  }
  assert.equal(await dialog.getByRole("link", { name: /SEC filing/ }).getAttribute("href"), archive);
  assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
  const review = dialog.getByRole("button", { name: "Mark example as reviewed" });
  await review.click();
  await dialog.getByRole("status").getByText(/next annual result with \$36M/).waitFor();
  await dialog.getByRole("button", { name: "Done" }).click();
  await dialog.waitFor({ state: "hidden" });
  await preview.click();
  await review.waitFor();
  await guest.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  guest.off("request", watch);
  assert.deepEqual(updates, [], "Practising an update should never make API requests");
  await guest.locator('a[href="/research/V"]').first().waitFor();
  await guest.locator('a[href*="/research/V?compare=MA"]').first().waitFor();
  assert.ok(await guest.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await guest.locator('a[href="/research/MA"]').first().click();
  await guest.getByText(/No complete comparable four-quarter period/).waitFor();
  await guest.goBack();
  await guest.getByText(idea.title).first().waitFor();
  assert.deepEqual(submissions, [{ question }], "Back should restore the result without generating it again");
  assert.deepEqual(saves, []);
  const privateQuestion = "Do operating costs still grow more slowly than sales?";
  async function useFinding(page) {
    assert.equal(await page.getByRole("button", { name: /I own MA/ }).count(), 0);
    await page.getByRole("button", { name: /I own V / }).click();
    const dialog = page.getByRole("dialog", { name: "Your question for Visa" });
    const field = dialog.getByRole("textbox");
    assert.equal(await field.inputValue(), idea.companies[0].check);
    assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
    await field.fill("x".repeat(301));
    const proceed = dialog.getByRole("button", { name: "Continue to my position" });
    assert.equal(await proceed.isDisabled(), true);
    await field.fill(privateQuestion);
    await proceed.click();
    const stored = await page.evaluate(() => JSON.parse(sessionStorage.getItem("penkeep:research:v1:V")));
    assert.equal(stored.research.questions[0].question, privateQuestion);
    assert.equal(stored.research.questions[0].sources[0].url, archive);
  }
  await useFinding(guest);
  await guest.waitForURL(url => ["/login", "/register"].includes(url.pathname));
  assert.equal(new URL(guest.url()).searchParams.get("next"), "/connect?source=research&ticker=V");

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
  await member.getByRole("button", { name: "Try an example update" }).waitFor();
  assert.equal(submissions.length, 2, "Reopening a saved idea should not regenerate it");
  await useFinding(member);
  await member.getByRole("heading", { name: "Add V to your portfolio" }).waitFor();
  assert.equal(new URL(member.url()).search, "?source=research&ticker=V");
  assert.equal(saves.length, 1);
});

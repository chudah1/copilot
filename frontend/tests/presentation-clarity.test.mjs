import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = async (path) =>
  readFile(new URL(`../${path}`, import.meta.url), "utf8");

test("position header carries holding facts and the global note action", async () => {
  const header = await source(
    "src/app/dashboard/positions/[ticker]/position-header.tsx",
  );
  const page = await source("src/app/dashboard/positions/[ticker]/page.tsx");

  assert.match(header, />\s*\+ Note\s*</);
  assert.match(header, /Shares/);
  assert.match(header, /Current price/);
  assert.match(header, /Average cost/);
  assert.match(page, /<PositionNoteDialog/);
  assert.doesNotMatch(page, /showPositionDetails/);
});

test("long evidence and history lists are collapsed by default", async () => {
  const history = await source("src/components/thesis/conviction-log.tsx");
  const heldUp = await source(
    "src/components/monitoring/held-up-this-week.tsx",
  );
  const reviewed = await source(
    "src/components/monitoring/reviewed-this-week.tsx",
  );
  const audit = await source(
    "src/components/thesis/historical-audit-card.tsx",
  );

  assert.match(history, /resolvedDecisionEntries\.slice\(0, 2\)/);
  assert.match(history, /openDecisionEntries\.slice\(0, 2\)/);
  assert.match(history, /timelineEntries\.slice\(0, 3\)/);
  assert.match(heldUp, /items\.slice\(0, 3\)/);
  assert.match(reviewed, /items\.slice\(0, 3\)/);
  assert.match(audit, /results\.slice\(0, 3\)/);
});

test("homepage offers company research directly", async () => {
  const landing = await source("src/app/page.tsx");
  const search = await source("src/app/_mkt/stress-test-search.tsx");
  const research = await source("src/app/research/page.tsx");

  assert.match(landing, /<StressTestSearch/);
  assert.match(search, /Free company research/);
  assert.match(search, /router\.push\(`\/research\/\$\{encodeURIComponent\(ticker\)\}`\)/);
  assert.match(research, /Understand the business before you invest/);
});

test("portfolio surfaces use the same live total shown at a glance", async () => {
  const dashboard = await source("src/app/dashboard/page.tsx");

  assert.ok(
    (dashboard.match(/totalValue=\{displayTotalValue\}/g)?.length ?? 0) >= 2,
    "position surfaces should share the displayed live total",
  );
  assert.match(dashboard, /<AnimatedCurrency\s+value=\{displayTotalValue\}/);
  assert.doesNotMatch(dashboard, /totalValue=\{summary\?\.total_value \?\? 0\}/);
});

test("the price sparkline explains its period, prices and evidence markers", async () => {
  const sparkline = await source("src/components/portfolio/price-sparkline.tsx");

  assert.match(sparkline, /Price since you wrote this \$\{writtenNoun\}/);
  assert.match(sparkline, /Evidence that tested your \{writtenNoun\}/);
  assert.match(sparkline, /formatCurrency\(firstClose, data\.currency\)/);
  assert.match(sparkline, /<button/);
  assert.match(sparkline, /event\.title/);
});

import assert from "node:assert/strict";
import test from "node:test";
import { ideaCaseFinding } from "../src/lib/idea-case.ts";
import { ideaFigure, trackOptions } from "../src/lib/research-ideas.ts";
import type { ResearchSnapshot } from "../src/lib/research-report.ts";

const company = { ticker: "ONE", name: "One", role: "Supplier", check: "Is demand growing?", connection: "Sells equipment." };
function report(cik: number, year: number, day = 1): ResearchSnapshot {
  const url = `https://www.sec.gov/Archives/edgar/data/${cik}/000000000126000001/doc.htm`;
  const period_end = year + "-12-31";
  const filed_at = (year + 1) + "-01-0" + day;
  return { status: "available", period: "annual", ticker: "ONE", company_name: "One", period_end, as_of: filed_at, filed_at,
    source_url: url, metrics: [{ key: "revenue", value: year, label: "Sales", definition: "Sales", question: "Growth?",
      unit: "USD", sources: [{ url, filed_at, period_end }] }] };
}
const [reviewed] = trackOptions("ONE", report(1, 2023));
const [latest] = trackOptions("ONE", report(1, 2024, 2));
const track = { ticker: "ONE", reviewed, latest, checked_at: "2025-01-02" };

test("the idea handoff uses the newest comparable filing without moving the saved baseline", () => {
  const fresh = ideaCaseFinding(company, report(1, 2025), track);
  assert.equal(fresh?.item.value, 2025);
  assert.equal(fresh?.item.question, company.check);
  assert.equal(fresh?.saved, false);
  for (const old of [undefined, report(1, 2023), report(1, 2024, 1)]) {
    const saved = ideaCaseFinding(company, old, track);
    assert.equal(saved?.item.as_of, latest.as_of);
    assert.equal(saved?.saved, true);
  }
  assert.equal(track.reviewed.value, 2023);
});

test("rejects ticker reuse, malformed sources and noncomparable definitions", () => {
  assert.equal(ideaCaseFinding(company, report(2, 2025), track), null);
  const impossibleDate = report(1, 2025);
  impossibleDate.as_of = "2026-02-30";
  assert.equal(ideaCaseFinding(company, impossibleDate), null);
  assert.equal(ideaCaseFinding(company, undefined, { ...track, latest: { ...latest, key: "net_income" } }), null);
  const different = report(1, 2025);
  different.metrics[0].label = "Net revenue";
  assert.equal(ideaCaseFinding(company, different, track), null);
  for (const sources of [undefined, [], [null]]) {
    const invalid = report(1, 2025);
    Object.assign(invalid.metrics[0], { sources });
    assert.equal(ideaFigure(invalid, "ONE"), null);
    assert.equal(ideaCaseFinding(company, invalid), null);
  }
});

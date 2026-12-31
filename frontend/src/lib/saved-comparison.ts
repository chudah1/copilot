import { recordVisit, usageVisitor } from "./activation.ts";
import { getStoredAccessToken, signInMarker } from "./auth-tokens.ts";
import { comparisonValue, type Measure } from "./company-comparison.ts";
import { issuer } from "./research-ideas.ts";
import type { ResearchValuation } from "./research-valuation.ts";

// Never put account markers, companies or questions into telemetry or new
// storage. A same-tab navigation can hand the intent to the report in memory.
let pending: { href: string; at: number; session: string; visitor: string } | null = null;

function currentSession() {
  if (document.visibilityState !== "visible" || !getStoredAccessToken()) return null;
  try { return window.localStorage.getItem(signInMarker); } catch { return null; }
}

export function startSavedComparison(href: string) {
  const visitor = usageVisitor();
  const session = visitor && currentSession();
  pending = visitor && session ? { href, at: Date.now(), session, visitor } : null;
}

export function verifiedIssuer(row: ResearchValuation, ticker: string, measure: Measure) {
  if (row.ticker !== ticker || !row.period_end || !row.period_start || !row.as_of || comparisonValue(row, measure) == null) return null;
  const metrics = measure === "revenue_growth" ? [measure] : [measure, "revenue"];
  const cik = issuer(row.financial_sources?.[measure]?.[0]?.url);
  if (!cik) return null;
  for (const key of metrics) {
    const sources = row.financial_sources[key];
    if (!sources?.some(source => source?.period_end === row.period_end) ||
        !sources.every(source => issuer(source?.url) === cik)) return null;
  }
  return cik;
}

export function takeSavedComparison() {
  let intent = pending;
  pending = null;
  return (symbols: string[], measure: Measure, reports: (ResearchValuation | null | undefined)[]) => {
    if (!intent) return;
    const expected = "/research/" + symbols[0] + "?compare=" + symbols.slice(1).join(",") + "&measure=" + measure + "#compare";
    const age = Date.now() - intent.at;
    const attempt = intent;
    intent = null;
    if (age < 0 || age >= 60_000 || attempt.href !== expected ||
        attempt.visitor !== usageVisitor() || attempt.session !== currentSession() ||
        symbols.length < 2 || reports.length !== symbols.length) return;
    const issuers = new Set<string>();
    for (const [i, row] of reports.entries()) {
      if (row === undefined) continue; // Still loading. An error (null) is terminal.
      const id = row && verifiedIssuer(row, symbols[i], measure);
      if (!id || issuers.has(id)) return;
      issuers.add(id);
    }
    if (reports.includes(undefined)) intent = attempt;
    else if (reports.every(row => row?.as_of === reports[0]?.as_of)) recordVisit("comparison");
  };
}

import { getStoredAccessToken, signInMarker } from "./auth-tokens.ts";
import { staleCheck } from "./check-receipt.ts";
import { comparisonNotes, comparisonStarter, measures, type Measure } from "./company-comparison.ts";
import { issuer, matchesIssuer, type IdeaCompany, type ResearchIdea } from "./research-ideas.ts";
import { validFilingDate, type ResearchQuestion } from "./research-intent.ts";
import type { ResearchReturn } from "./research-return.ts";
import type { ResearchValuation } from "./research-valuation.ts";
import { verifiedIssuer } from "./saved-comparison.ts";

type Peer = { ticker: string; cik: string };
export type QuietPair = { left: Peer; right: { ticker: string; cik?: string }; measure: Measure };

function savedPeer(ticker: string, figures: (ResearchQuestion | null | undefined)[], company?: IdeaCompany, idea?: ResearchIdea): Peer | null {
  const filings = idea?.mode === "filing" ? idea.sources.filter(s =>
    idea.companies.length === 1 || s.title.startsWith(ticker + " · ")) : null;
  const cik = company?.cik || issuer(company?.filing_url) || issuer(figures[0]?.sources?.[0]?.url) || issuer(filings?.[0]?.url);
  if (!cik || !/^[1-9]\d{0,9}$/.test(cik) || !/^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(ticker)) return null;
  if (company && !matchesIssuer(company, cik)) return null;
  if (filings && (!filings.length || filings.some(s => issuer(s.url) !== cik))) return null;
  if (figures.some(q => !q?.sources?.length || q.sources.some(s => issuer(s.url) !== cik))) return null;
  return { ticker, cik };
}

export function quietPair(item: ResearchReturn, now = Date.now()): QuietPair | null {
  if (item.kind !== "quiet" || item.gap || !item.checkedAt || !(Date.parse(item.checkedAt) <= now)
      || staleCheck(item.checkedAt, now)) return null;
  const { idea, company } = item;
  const tracks = idea?.tracks ?? [];
  const figures = company ? company.reviewed : tracks.map(t => t.reviewed);
  const measure = measures.find(m => figures.some(q => q.key === m.key))?.key ?? "net_income";
  const peers = (idea?.idea.companies ?? []).map(c => {
    const matched = tracks.filter(t => t.ticker === c.ticker);
    return { tracked: matched.length, peer: savedPeer(c.ticker, matched.flatMap(t => [t.reviewed, t.latest]), c, idea?.idea) };
  }).sort((a, b) => b.tracked - a.tracked);
  const left = company ? savedPeer(company.ticker, [...company.questions, ...company.reviewed, ...company.latest])
    : peers[0]?.tracked ? peers[0].peer : null;
  if (!left) return null;
  if (peers.length > 1) {
    const right = peers.find(({ peer }) => peer && peer.cik !== left.cik && peer.ticker !== left.ticker)?.peer;
    return right ? { left, right, measure } : null;
  }
  const starter = comparisonStarter(left.ticker);
  return starter ? { left, right: { ticker: starter.peer }, measure } : null;
}

// Use the same fiscal-year tolerance as the filing reports (including 53-week years).
function yearApart(start: string, end: string) {
  const days = (Date.parse(end) - Date.parse(start)) / 86_400_000;
  return days >= 350 && days <= 380;
}

function currentReport(row: ResearchValuation, peer: QuietPair["right"], measure: Measure, today: string) {
  if (row.as_of !== today || !validFilingDate(row.period_start) || !validFilingDate(row.period_end)
      || !yearApart(row.period_start, row.period_end) || !row.revenue_tag || !row.revenue_label
      || (measure === "net_income" && !row.net_income_tag)) return null;
  const keys = measure === "revenue_growth" ? [measure] : [measure, "revenue"];
  for (const key of keys) {
    const sources = row.financial_sources?.[key];
    if (!Array.isArray(sources) || !sources.every(s => validFilingDate(s?.period_end) && validFilingDate(s.filed_at)
      && s.period_end <= s.filed_at && s.filed_at <= today)) return null;
    if (key === "revenue_growth" && !sources.some(s => yearApart(s.period_end, row.period_end!))) return null;
  }
  const cik = verifiedIssuer(row, peer.ticker, measure);
  return peer.cik && cik !== peer.cik ? null : cik;
}

export function quietSuggestion(pair: QuietPair, a?: ResearchValuation | null, b?: ResearchValuation | null, now = Date.now()) {
  const { left, right, measure } = pair;
  if (!a || !b || comparisonNotes([a, b], measure).length) return null;
  const today = new Date(now).toISOString().slice(0, 10);
  const first = currentReport(a, left, measure, today);
  const second = currentReport(b, right, measure, today);
  if (!first || !second || first === second) return null;
  const metric = { revenue_growth: "revenue growth", net_income: "profit margins", free_cash_flow: "free cash flow per $100 of revenue" }[measure];
  return {
    href: `/research/${left.ticker}?compare=${right.ticker}&measure=${measure}#compare`,
    label: `Compare ${metric}: ${left.ticker} and ${right.ticker}`,
  };
}

// The same pair in reverse is still the same suggestion. The session marker is
// random per login; only the digest goes into the tab's normal research cache.
export async function unusedComparison(left: string, right: string, measure: Measure) {
  try {
    const marker = window.localStorage.getItem(signInMarker);
    if (!marker || !getStoredAccessToken()) return null;
    const input = JSON.stringify([marker, measure, [left, right].sort()]);
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
    const key = "penkeep:research:v1:pair:" + Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    const available = () => getStoredAccessToken() && marker === window.localStorage.getItem(signInMarker)
      && !window.sessionStorage.getItem(key);
    if (!available()) return null;
    return () => {
      try {
        if (!available()) return false;
        window.sessionStorage.setItem(key, "1");
        return true;
      } catch { return false; }
    };
  } catch { return null; }
}

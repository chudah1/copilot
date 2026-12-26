import { issuer } from "./idea-example.ts";
import { trackOptions, type IdeaCompany, type IdeaTrack } from "./research-ideas.ts";
import { isResearchFinding, type ResearchQuestion } from "./research-intent.ts";
import type { ResearchSnapshot } from "./research-report";

function filingOrder(item: ResearchQuestion) {
  return item.period_end + ":" + item.sources.map(s => s.filed_at).sort().at(-1);
}

// Carry one dated finding. Never silently substitute a different metric for a followed one.
export function ideaCaseFinding(company: IdeaCompany, report?: ResearchSnapshot, track?: IdeaTrack) {
  if (track && track.ticker !== company.ticker) return null;
  if (report && report.ticker !== company.ticker) return null;
  const options = trackOptions(company.ticker, report);
  const fresh = track
    ? options.find(o => o.key === track.reviewed.key && o.period === track.reviewed.period)
    : options.find(o => o.key === "revenue") ?? options[0];
  const baseline = track?.reviewed ?? fresh;
  if (!baseline || baseline.period === "quarterly") return null;
  const cik = issuer(baseline.sources?.[0]?.url);
  if (!cik || (company.filing_url && issuer(company.filing_url) !== cik)
    || (report?.source_url && issuer(report.source_url) !== cik)) return null;
  let best = baseline;
  for (const item of [baseline, track?.latest, fresh]) {
    if (!item) continue;
    if (item.key !== baseline.key || item.period !== baseline.period
      || item.label !== baseline.label || item.unit !== baseline.unit
      || !isResearchFinding(item)
      || !item.sources.some(s => s.period_end === item.period_end)
      || item.sources.some(s => issuer(s.url) !== cik || s.filed_at > item.as_of || s.period_end > s.filed_at)) return null;
    if (filingOrder(item) >= filingOrder(best)) best = item;
  }
  return { item: { ...best, question: company.check.trim() }, saved: best !== fresh };
}

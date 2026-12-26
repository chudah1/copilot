import { annualChange, type AnnualResult } from "./annual-trends.ts";
import type { IdeaCompany } from "./research-ideas";
import type { ResearchSnapshot } from "./research-report";

const day = 86_400_000;

function validDate(value?: string | null): value is string {
  return !!value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value))
    && new Date(value).toISOString().slice(0, 10) === value;
}

function issuer(url: string) {
  const match = /^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/(\d{1,10})\/\d{18}\/[\w-]+\.html?$/.exec(url);
  return match?.[1].replace(/^0+/, "");
}

function fullYear(row: AnnualResult, cik: string, cutoff: string): row is AnnualResult & { period_start: string } {
  const { period_start: start, period_end: end, source } = row;
  if (!validDate(start) || !validDate(end) || !validDate(source?.filed_at)) return false;
  const days = (Date.parse(end) - Date.parse(start)) / day;
  return days >= 350 && days <= 380 && Number.isFinite(row.revenue) && row.revenue >= 0
    && source.period_end === end && end <= source.filed_at && source.filed_at <= cutoff
    && issuer(source.url) === cik;
}

// Use the newest pair only. Never skip a flat or unusable year to find a more dramatic change.
export function exampleChange(company: IdeaCompany, report?: ResearchSnapshot) {
  if (report?.status !== "available" || report.ticker !== company.ticker || !validDate(report.as_of)
    || !validDate(report.period_end) || report.period_end > report.as_of || !report.history?.length) return null;
  if (report.history.some(point => !validDate(point?.period_end))) return null;
  const [after, before, older] = [...report.history].sort((a, b) => b.period_end.localeCompare(a.period_end));
  if (!before || older?.period_end === before.period_end || after.period_end > report.period_end
    || (report.period === "annual" && report.period_end !== after.period_end)) return null;
  const cik = issuer(after.source?.url);
  if (!cik || (company.filing_url && issuer(company.filing_url) !== cik)
    || (report.source_url && issuer(report.source_url) !== cik)
    || !fullYear(after, cik, report.as_of) || !fullYear(before, cik, after.source.filed_at)
    || Date.parse(after.period_start) - Date.parse(before.period_end) !== day) return null;
  const label = after.revenue_label;
  if (!after.revenue_tag || (label !== "Revenue" && label !== "Net revenue")) return null;
  const percent = annualChange(after, before, "revenue");
  return percent && Number.isFinite(percent) ? { before, after, percent, label } : null;
}

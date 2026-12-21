import type { AnnualResult } from "./annual-trends";
import { metricValue, type ResearchPeriod, type ResearchQuestion } from "./research-intent.ts";

export type FinancialMetric = Pick<ResearchQuestion, "key" | "label" | "question" | "unit" | "sources"> & {
  definition: string;
  value: number | null;
};

export interface ResearchSnapshot {
  ticker: string;
  company_name: string;
  as_of: string;
  status: "available" | "unavailable" | "unsupported";
  period_end: string | null;
  filed_at: string | null;
  source_url: string | null;
  period: ResearchPeriod;
  metrics: FinancialMetric[];
  history?: AnnualResult[];
}

// Only the default, undated view can choose a different period.
export function reportPath(ticker: string, period?: ResearchPeriod, asOf = "") {
  const suffix = asOf ? "&as_of=" + encodeURIComponent(asOf) : period ? "" : "&fallback=annual";
  return `/api/research/companies/${encodeURIComponent(ticker)}?period=${period ?? "ttm"}${suffix}`;
}

type Figure = Pick<FinancialMetric, "key" | "value" | "label" | "unit" | "sources">;

export function growthSentence(growth: number, bank: boolean, period: ResearchPeriod) {
  const comparison = period === "quarterly" ? "the same quarter last year"
    : period === "annual" ? "the previous financial year" : "the previous 12 months";
  const pct = Math.abs(growth) < 0.05 ? "less than 0.1" : Number(Math.abs(growth).toFixed(1));
  const change = growth === 0 ? "stayed flat" : `${growth > 0 ? "rose" : "fell"} ${pct}%`;
  return `${bank ? "Net revenue" : "Sales"} ${change} compared with ${comparison}.`;
}

export function reportLead(metrics: Figure[], period: ResearchPeriod) {
  const find = (key: string) => metrics.find(m => m.key === key && m.sources.length && Number.isFinite(m.value));
  const revenue = find("revenue");
  if (!revenue || revenue.value == null) return null;
  const bank = revenue.label === "Net revenue";
  const subject = bank ? "Net revenue" : "Sales";
  const growth = find("revenue_growth")?.value;
  const income = find("net_income")?.value;
  const headline = growth == null ? `${subject} ${bank ? "was" : "were"} ${metricValue(revenue)}.`
    : growthSentence(growth, bank, period);
  if (income == null || revenue.value <= 0) return headline;
  if (income === 0) return headline + " The company broke even.";
  const ratio = Math.abs(income) / revenue.value * 100;
  if (!Number.isFinite(ratio)) return headline;
  const amount = ratio < 0.01 ? "less than $0.01" : "$" + ratio.toFixed(2);
  return headline + ` For every $100 in ${bank ? "net revenue" : "sales"}, the company ${income > 0 ? "earned" : "lost"} ${amount}${income > 0 ? " after expenses" : ""}.`;
}

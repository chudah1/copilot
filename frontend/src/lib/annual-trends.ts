import type { FinancialSource } from "./research-intent";

export interface AnnualResult {
  period_start?: string;
  period_end: string;
  revenue: number;
  revenue_tag?: string;
  revenue_label?: string;
  net_income: number | null;
  net_income_tag?: string | null;
  operating_cash_flow: number | null;
  operating_margin?: number | null;
  source: FinancialSource;
}

export type Trend = "revenue" | "net_income" | "operating_cash_flow" | "net_margin" | "operating_margin";

export function isMargin(trend: Trend) {
  return trend === "net_margin" || trend === "operating_margin";
}

export function annualValue(point: AnnualResult, trend: Trend) {
  if (trend !== "net_margin") return point[trend] ?? null;
  return point.revenue > 0 && point.net_income !== null ? 100 * point.net_income / point.revenue : null;
}

export function annualChange(point: AnnualResult, prior: AnnualResult | undefined, trend: Trend) {
  if (!prior) return null;
  const days = (Date.parse(point.period_end) - Date.parse(prior.period_end)) / 86_400_000;
  if (days < 350 || days > 380) return null;
  const comparison = compareYears(prior, point, trend);
  return isMargin(trend) ? comparison.difference : comparison.percent;
}

export function compareYears(prior: AnnualResult, point: AnnualResult, trend: Trend) {
  const current = annualValue(point, trend);
  const previous = annualValue(prior, trend);
  const unavailable = { difference: null, percent: null };
  if (current === null || previous === null) return { ...unavailable, reason: "Missing figure" };
  if (prior.period_start && point.period_start) {
    const length = (end: string, start: string) => Date.parse(end) - Date.parse(start);
    if (Math.abs(length(point.period_end, point.period_start) - length(prior.period_end, prior.period_start)) > 14 * 86_400_000) {
      return { ...unavailable, reason: "Different year lengths" };
    }
  }
  const revenueChanged = (point.revenue_label ?? "Revenue") !== (prior.revenue_label ?? "Revenue") ||
    point.revenue_tag !== prior.revenue_tag;
  const incomeChanged = point.net_income_tag !== prior.net_income_tag;
  if ((revenueChanged && (trend === "revenue" || isMargin(trend))) ||
    (incomeChanged && (trend === "net_income" || trend === "net_margin"))) {
    return { ...unavailable, reason: "Different definitions" };
  }
  const difference = current - previous;
  return { difference, percent: !isMargin(trend) && previous > 0 ? 100 * difference / previous : null, reason: null };
}

// Use a common zero baseline, including when every observation is a loss.
export function chartScale(values: (number | null)[]) {
  const numbers = values.filter(value => value !== null);
  const max = Math.max(0, ...numbers);
  const min = Math.min(0, ...numbers);
  const magnitude = Math.max(max, -min) || 1;
  const step = 10 ** Math.floor(Math.log10(magnitude));
  const interval = [0.25, 0.5, 1, 2, 2.5, 5].map(n => n * step)
    .find(n => Math.ceil(max / n) + Math.ceil(-min / n) <= 5) ?? magnitude;
  const top = Math.ceil(max / interval) || (min === 0 ? 1 : 0);
  const bottom = Math.floor(min / interval);
  const ticks = Array.from({ length: top - bottom + 1 }, (_, i) => (top - i) * interval);
  const position = (value: number) => 100 * (value / interval - bottom) / (top - bottom);
  return { ticks, position };
}

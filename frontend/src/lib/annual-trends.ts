import type { FinancialSource } from "./research-intent";

export interface AnnualResult {
  period_end: string;
  revenue: number;
  revenue_label?: string;
  net_income: number | null;
  operating_cash_flow: number | null;
  source: FinancialSource;
}

export type Trend = "revenue" | "net_income" | "operating_cash_flow" | "net_margin";

export function annualValue(point: AnnualResult, trend: Trend) {
  if (trend !== "net_margin") return point[trend];
  return point.revenue > 0 && point.net_income !== null ? 100 * point.net_income / point.revenue : null;
}

export function annualChange(point: AnnualResult, prior: AnnualResult | undefined, trend: Trend) {
  if (!prior) return null;
  const days = (Date.parse(point.period_end) - Date.parse(prior.period_end)) / 86_400_000;
  if (days < 350 || days > 380) return null;
  if ((trend === "revenue" || trend === "net_margin") &&
    (point.revenue_label ?? "Revenue") !== (prior.revenue_label ?? "Revenue")) return null;
  const current = annualValue(point, trend);
  const previous = annualValue(prior, trend);
  if (current === null || previous === null) return null;
  if (trend === "net_margin") return current - previous;
  return previous > 0 ? 100 * (current - previous) / previous : null;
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

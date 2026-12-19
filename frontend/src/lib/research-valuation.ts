export interface ResearchFinancialSource {
  filed_at: string;
  period_end: string;
  url: string;
}

export interface ResearchValuation {
  ticker: string;
  company_name: string;
  as_of: string;
  status: "available" | "unavailable" | "unsupported";
  period_start?: string | null;
  revenue_tag?: string | null;
  net_income_tag?: string | null;
  period_end: string | null;
  revenue: number | null;
  revenue_label: string;
  net_income: number | null;
  free_cash_flow: number | null;
  operating_margin: number | null;
  revenue_growth: number | null;
  net_interest_income: number | null;
  book_equity: number | null;
  shares: number | null;
  shares_date: string | null;
  shares_source: ResearchFinancialSource | null;
  equity_source: ResearchFinancialSource | null;
  financial_sources: Record<string, ResearchFinancialSource[]>;
  quote: { price: number; date: string; source: string; split_basis_verified: boolean } | null;
  multiples: Multiples | null;
  quote_mode: "manual" | "provider";
}

export interface Multiples {
  market_cap: number;
  price_earnings: number | null;
  price_sales: number | null;
  price_book: number | null;
  price_free_cash_flow: number | null;
}

const positive = (value: number | null | undefined): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;

export function manualMultiples(data: ResearchValuation, marketCapBillions: string): Multiples | null {
  if (data.status !== "available" || !marketCapBillions.trim()) return null;
  const marketCap = Number(marketCapBillions) * 1e9;
  if (!positive(marketCap)) return null;
  const multiple = (denominator: number | null) => positive(denominator) ? marketCap / denominator : null;
  return { market_cap: marketCap, price_earnings: multiple(data.net_income), price_sales: multiple(data.revenue),
    price_book: multiple(data.book_equity), price_free_cash_flow: multiple(data.free_cash_flow) };
}

export interface EarningsScenario {
  growthPct: number;
  multiple: number;
  discountPct: number;
  years: number;
}

/** An illustrative present value of the terminal equity value, ignoring
 * distributions and dilution. No estimated probability or recommendation. */
export function earningsScenarioValue(earnings: number | null, scenario: EarningsScenario): number | null {
  const { growthPct, multiple, discountPct, years } = scenario;
  if (!positive(earnings) || ![growthPct, multiple, discountPct, years].every(Number.isFinite) ||
      growthPct < -99 || growthPct > 100 || multiple < 0.1 || multiple > 200 ||
      discountPct < 0 || discountPct > 100 || years < 1 || years > 10 || !Number.isInteger(years)) return null;
  const value = earnings * (1 + growthPct / 100) ** years * multiple / (1 + discountPct / 100) ** years;
  return Number.isFinite(value) ? value : null;
}

export function researchValuationPath(ticker: string, date: string) {
  return `/api/research/companies/${encodeURIComponent(ticker)}/valuation${date ? `?as_of=${encodeURIComponent(date)}` : ""}`;
}

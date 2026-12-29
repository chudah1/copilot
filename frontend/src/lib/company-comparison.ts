import type { ResearchValuation } from "./research-valuation.ts";

const pairs = [
  [["V", "Visa"], ["MA", "Mastercard"], "Visa and Mastercard run payment networks. Their revenue includes fees for processing payments, not the full amount shoppers spend."],
  [["NVDA", "NVIDIA"], ["AMZN", "Amazon"], "Nvidia sells chips for data centres. Amazon rents out computing power. These figures cover the whole company, including Amazon’s retail business."],
  [["COST", "Costco"], ["NFLX", "Netflix"], "Costco sells memberships and goods. Netflix sells access to shows. Compare what each keeps after costs, not just what it sells."],
  [["MCD", "McDonald’s"], ["SBUX", "Starbucks"], "McDonald’s collects rent and royalties from franchisees. Starbucks runs many of its own stores. A customer’s purchase counts differently in each company’s sales."],
] as const;

export function comparisonStarter(ticker: string) {
  const pair = pairs.find(([a, b]) => ticker === a[0] || ticker === b[0]);
  if (!pair) return;
  const [a, b, context] = pair;
  const [primary, peer] = ticker === a[0] ? [a, b] : [b, a];
  return { peer: peer[0], companies: primary[1] + " and " + peer[1], context };
}

export function comparisonPeers(primary: string, raw: string | null) {
  const symbols = (raw ?? "").toUpperCase().split(",").map(value => value.trim());
  return [...new Set(symbols.filter(s => s !== primary && /^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(s)))].slice(0, 2);
}

export const measures = [
  { key: "revenue_growth", label: "Growth", question: "How fast did revenue change?",
    detail: "Revenue in the last four quarters compared with the four before them." },
  { key: "net_income", label: "Profit", question: "How much profit came from $100 of revenue?",
    detail: "Net income after expenses, interest and taxes, divided by revenue. A negative figure means a loss." },
  { key: "free_cash_flow", label: "Cash", question: "How much cash was left per $100 of revenue?",
    detail: "Cash from operations minus capital spending, divided by revenue. A negative figure means the business used more cash than it generated." },
] as const;
export type Measure = typeof measures[number]["key"];

export function comparisonValue(data: ResearchValuation, key: Measure) {
  const value = data[key];
  if (data.status !== "available" || value == null || !Number.isFinite(value)) return null;
  if (key === "revenue_growth") return value;
  if (data.revenue == null || data.revenue <= 0 || !Number.isFinite(data.revenue)) return null;
  const ratio = value / data.revenue * 100;
  return Number.isFinite(ratio) ? ratio : null;
}

export function comparisonNotes(rows: ResearchValuation[], key: Measure) {
  if (rows.length < 2) return [];
  const notes: string[] = [];
  const differs = (field: keyof ResearchValuation) => rows.some(r => r[field] !== rows[0][field]);
  if (differs("as_of")) notes.push("These reports were checked on different dates. Refresh to use the same date.");
  if (rows.some(r => !r.period_start || !r.period_end)) {
    notes.push("We couldn’t verify the full reporting periods.");
  } else if (differs("period_start") || differs("period_end")) {
    notes.push("The reporting periods differ. The figures don’t cover exactly the same months.");
  }
  if (differs("revenue_label")) {
    notes.push("Bank net revenue already deducts interest expense. It isn’t the same as sales at other companies.");
  } else if (differs("revenue_tag")) {
    notes.push("The filings use different revenue definitions. Check what each company counts as a sale.");
  }
  if (key === "net_income" && differs("net_income_tag")) {
    notes.push("The companies report profit on different bases. One figure may include earnings attributable to other owners.");
  }
  return notes;
}

export interface TickerResult {
  ticker: string;
  name: string;
  exchange: string;
}

// A small fast path for the examples and familiar searches. Keep the full
// symbol lookup for ambiguous inputs; in particular don't guess a share class.
export const searchExamples = [
  { ticker: "NVDA", name: "NVIDIA" },
  { ticker: "AAPL", name: "Apple" },
  { ticker: "MSFT", name: "Microsoft" },
];
const commonCompanies = [
  ...searchExamples,
  { ticker: "AMZN", name: "Amazon" },
  { ticker: "COST", name: "Costco" },
  { ticker: "MCD", name: "McDonald’s" },
  { ticker: "NFLX", name: "Netflix" },
  { ticker: "SBUX", name: "Starbucks" },
  { ticker: "UBER", name: "Uber" },
  { ticker: "TSLA", name: "Tesla" },
  { ticker: "META", name: "Meta" },
  { ticker: "AMD", name: "Advanced Micro Devices" },
  { ticker: "V", name: "Visa" },
  { ticker: "MA", name: "Mastercard" },
];
const normalize = (term: string) => term.trim().toUpperCase().replace(/['’]/g, "");

export function instantCompany(query: string) {
  const term = normalize(query);
  return commonCompanies.find(row => row.ticker === term || normalize(row.name) === term);
}

export function directSymbol(query: string) {
  const term = query.trim().toUpperCase();
  return /^[A-Z]{1,5}([.-][A-Z]{1,2})?$/.test(term) ? term : null;
}

function getSearchPriority(query: string, result: TickerResult) {
  const normalizedQuery = query.trim().toUpperCase();
  const ticker = result.ticker.toUpperCase();
  const name = result.name.toUpperCase();
  const exchange = result.exchange.toUpperCase();

  let score = 0;

  if (ticker === normalizedQuery) score += 120;
  else if (ticker.startsWith(normalizedQuery)) score += 55;

  if (name === normalizedQuery) score += 90;
  else if (name.startsWith(normalizedQuery)) score += 28;
  else if (name.includes(normalizedQuery)) score += 10;

  if (["NMS", "NYQ", "NGM", "ASE"].includes(exchange)) score += 8;
  if (ticker.includes(".")) score -= 6;
  if (/\b(ETF|TRUST|FUND|DAILY|BULL|BEAR|SHORT|LONG|2X|3X)\b/i.test(result.name)) score -= 18;

  return score;
}

export function rankMatches(query: string, matches: TickerResult[]) {
  return matches.slice().sort((a, b) => getSearchPriority(query, b) - getSearchPriority(query, a)).slice(0, 6);
}

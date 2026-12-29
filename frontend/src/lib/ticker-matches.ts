export interface TickerResult {
  ticker: string;
  name: string;
  exchange: string;
}

export interface CompanySearchResult {
  matches: TickerResult[];
  exact_ticker: string | null;
}

// Editorial links only. Typed names always go through company search.
export const searchExamples = [
  { ticker: "NVDA", name: "NVIDIA" },
  { ticker: "AAPL", name: "Apple" },
  { ticker: "MSFT", name: "Microsoft" },
];

export function selectedTicker({ matches, exact_ticker }: CompanySearchResult, index = -1) {
  return matches[index]?.ticker ?? matches.find(row => row.ticker === exact_ticker)?.ticker;
}

export function directSymbol(query: string) {
  const term = query.trim().toUpperCase();
  return /^[A-Z]{1,5}([.-][A-Z]{1,2})?$/.test(term) ? term : null;
}

// Questions go in the research POST body, never the ticker autocomplete URL.
export function isResearchQuestion(query: string) {
  const term = query.trim();
  return term.endsWith("?") || /^(?:how|why|what|where|when|who|which)(?:['’](?:s|re|d))?\s/i.test(term)
    || /^(?:explain|compare|describe|tell me|show me|latest|recent|news (?:on|about|for))\s/i.test(term)
    || /^(?:is|are|can|do|does|did|has|have|was|were|should|would|could|will)\s+(?!&)\S/i.test(term)
    || /\s(?:vs\.?|versus)(?:\s|$)/i.test(term)
    || /\s(?:today|yesterday|this week|last quarter)$/i.test(term)
    || /\s(?:closing price|last close|stock price|share price)$/i.test(term)
    || /\s(?:earnings|revenue|net income|profit|(?:gross|operating|profit) margin|sales growth|cash flow|news|current ratio)(?:\s|$)/i.test(term);
}

// A name and a short question can look identical. Check ambiguous input
// against penKeep's own directory first; let the user choose what happens next.
export function searchMode(query: string, companyOnly = false) {
  const term = query.trim();
  if (!term) return "empty";
  if (isResearchQuestion(term)) return companyOnly ? "invalid" : "question";
  const ambiguous = !companyOnly && /\s/.test(term);
  if (term.length > 100) return ambiguous && term.length <= 500 ? "ask-only" : "invalid";
  return ambiguous ? "directory" : "listings";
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

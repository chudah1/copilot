const EVENT_TYPE_LABELS: Record<string, string> = {
  price_move: "Price move",
  macro_series_change: "Economic indicator",
  earnings_surprise: "Earnings surprise",
  earnings_call_transcript: "Earnings call",
  upcoming_earnings: "Upcoming earnings",
  metric_threshold: "Metric breach",
  edgar_8k: "SEC filing",
  insider_transaction: "Insider activity",
  gemini_news: "News",
  news_keyword_match: "News",
  news_or_earnings_candidate: "News",
};

export function evidenceLabel(type: string) {
  return EVENT_TYPE_LABELS[type] ?? type.replaceAll("_", " ");
}

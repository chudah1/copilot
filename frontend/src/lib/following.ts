import { isQuestionSelection, metricValue, type ResearchPeriod, type ResearchQuestion } from "./research-intent.ts";

export interface Follow {
  ticker: string;
  company_name: string;
  next_check?: string | null;
  questions: ResearchQuestion[];
  reviewed: ResearchQuestion[];
  latest: (ResearchQuestion | null)[];
  checked_at: string;
  failed_at?: string | null;
  created_at: string;
}

export function changedFigures(row: Follow) {
  return row.latest.flatMap((latest, index) => {
    const prior = row.reviewed[index];
    if (!latest || !prior || (prior.value === latest.value && prior.period_end === latest.period_end)) return [];
    return [{ prior, latest }];
  });
}

export function followingFeed(rows: Follow[]) {
  const entries = rows.map(row => ({ row, changes: changedFigures(row) }));
  const updates = entries.filter(item => item.changes.length > 0);
  const quiet = entries.filter(item => !item.changes.length);
  return { updates, all: [...updates, ...quiet] };
}

export function figureUpdate(prior: ResearchQuestion, latest: ResearchQuestion) {
  if (prior.period_end === latest.period_end) return "Revised figure";
  if (prior.value === latest.value) return "New period · unchanged";
  return latest.period === "quarterly" ? "New quarter" : latest.period === "annual" ? "New financial year" : "New 12-month period";
}

type ComparableValue = Pick<ResearchQuestion, "unit" | "key" | "value">;
export function comparedValues(prior: ComparableValue, latest: ComparableValue) {
  const labels = [metricValue(prior), metricValue(latest)];
  if (prior.value === latest.value || labels[0] !== labels[1]) return labels;
  // Use more precision only when the usual rounding would hide a revision.
  return [prior, latest].map(q => {
    const number = q.value.toLocaleString("en-US", {
      maximumSignificantDigits: 17,
      ...(q.unit === "USD" ? { style: "currency", currency: "USD" } : {}),
      signDisplay: q.key === "revenue_growth" ? "exceptZero" : "auto",
    });
    return number + (q.unit === "percent" ? "%" : q.unit === "ratio" ? "×" : "");
  });
}

// A copied URL must never be enough to subscribe another account.
const KEY = "penkeep:follow-request";
export function prepareFollow(ticker: string, questions: ResearchQuestion[], date: string, period?: ResearchPeriod) {
  if (!isQuestionSelection(questions)) throw new Error("Choose up to three figures with a question for each.");
  const id = crypto.randomUUID();
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ id, ticker, questions, at: Date.now() }));
  } catch {
    throw new Error("Allow storage in this tab to keep your figures while you sign in.");
  }
  const params = new URLSearchParams({ follow: id });
  if (date) params.set("as_of", date);
  if (period) params.set("period", period);
  return `/research/${encodeURIComponent(ticker)}?${params}`;
}

export function pendingFollow(ticker: string, id: string): ResearchQuestion[] | null {
  try {
    const draft = JSON.parse(sessionStorage.getItem(KEY) ?? "{}");
    const age = Date.now() - draft.at;
    if (!id || draft.id !== id || draft.ticker !== ticker || !isQuestionSelection(draft.questions)
      || !Number.isFinite(draft.at) || age < 0 || age >= 3_600_000) return null;
    return draft.questions;
  } catch { return null; }
}

export function followPreview(next: string | null) {
  const match = next?.match(/^\/research\/([A-Z0-9][A-Z0-9._-]{0,19})\?([^#]+)/);
  if (!match) return null;
  const [, ticker, query] = match;
  const id = new URLSearchParams(query).get("follow");
  return id ? { ticker, questions: pendingFollow(ticker, id) } : null;
}

export function finishFollow(id: string) {
  try {
    if (JSON.parse(sessionStorage.getItem(KEY) ?? "{}").id === id) sessionStorage.removeItem(KEY);
  } catch { /* Already saved remotely. */ }
}

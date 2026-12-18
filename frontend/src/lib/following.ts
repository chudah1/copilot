import { metricValue, type ResearchQuestion } from "./research-intent.ts";

export interface Follow {
  ticker: string;
  company_name: string;
  questions: ResearchQuestion[];
  reviewed: ResearchQuestion[];
  latest: (ResearchQuestion | null)[];
  checked_at: string;
  created_at: string;
}

export function changedFigures(row: Follow) {
  return row.latest.flatMap((latest, index) => {
    const prior = row.reviewed[index];
    if (!latest || !prior || (prior.value === latest.value && prior.period_end === latest.period_end)) return [];
    return [{ prior, latest }];
  });
}

export function reasonStarter(ticker: string, questions: ResearchQuestion[]) {
  const observations = questions.map(q => {
    const period = q.period === "ttm" ? "12 months" : q.period === "quarterly" ? "quarter" : "year";
    const date = new Date(q.period_end + "T00:00:00Z").toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
    const when = ["current_ratio", "deposits"].includes(q.key) ? `on ${date}` : `for the ${period} ending ${date}`;
    return `${q.label} was ${metricValue(q)} ${when}`;
  });
  return `${observations.join(". ")}. I own ${ticker} because `;
}

// A copied URL must never be enough to subscribe another account.
const KEY = "penkeep:follow-request";
export function prepareFollow(ticker: string, questions: ResearchQuestion[], date: string) {
  const id = crypto.randomUUID();
  sessionStorage.setItem(KEY, JSON.stringify({ id, ticker, questions, at: Date.now() }));
  const params = new URLSearchParams({ follow: id });
  if (date) params.set("as_of", date);
  return `/research/${encodeURIComponent(ticker)}?${params}`;
}

export function pendingFollow(ticker: string, id: string): ResearchQuestion[] | null {
  try {
    const draft = JSON.parse(sessionStorage.getItem(KEY) ?? "{}");
    if (draft.id !== id || draft.ticker !== ticker || !Array.isArray(draft.questions)
      || !Number.isFinite(draft.at) || Date.now() - draft.at > 3_600_000) return null;
    return draft.questions;
  } catch { return null; }
}

export function finishFollow() {
  try { sessionStorage.removeItem(KEY); } catch { /* Already saved remotely. */ }
}

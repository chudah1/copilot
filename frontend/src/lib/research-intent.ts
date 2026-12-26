import type { ConvictionLogEntry } from "@/types";

export type ResearchPeriod = "annual" | "quarterly" | "ttm";
export type FinancialSource = { filed_at: string; period_end: string; url: string };
export type ResearchQuestion = {
  key: string;
  label: string;
  question: string;
  value: number;
  unit: "USD" | "percent" | "ratio";
  period: ResearchPeriod;
  period_end: string;
  as_of: string;
  sources: FinancialSource[];
};
export type CaseResearch = { ticker: string; questions: ResearchQuestion[] };

export function metricValue(metric: Pick<ResearchQuestion, "unit" | "key"> & { value: number | null }) {
  if (metric.value === null) return "Not available";
  if (metric.unit === "percent") {
    const sign = metric.key === "revenue_growth" && metric.value > 0 ? "+" : "";
    return `${sign}${metric.value.toFixed(1)}%`;
  }
  if (metric.unit === "ratio") return `${metric.value.toFixed(2)}×`;
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 }).format(metric.value);
}

export function questionId(q: Pick<ResearchQuestion, "key" | "period" | "as_of">) {
  return [q.key, q.period, q.as_of].join(":");
}

export function validFilingDate(value?: string | null): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value))
    && new Date(value).toISOString().slice(0, 10) === value;
}

export function isResearchFinding(q: Omit<ResearchQuestion, "question">) {
  return q && typeof q.key === "string" && typeof q.label === "string"
    && Number.isFinite(q.value) && ["percent", "ratio", "USD"].includes(q.unit)
    && ["annual", "quarterly", "ttm"].includes(q.period)
    && [q.as_of, q.period_end].every(validFilingDate)
    && Array.isArray(q.sources) && q.sources.length > 0
    && q.sources.every(s => typeof s?.url === "string" && s.url.startsWith("https://www.sec.gov/Archives/")
      && validFilingDate(s.filed_at) && validFilingDate(s.period_end));
}

function isQuestion(q: ResearchQuestion) {
  return isResearchFinding(q) && typeof q.question === "string" && q.question.trim().length > 0 && q.question.length <= 300;
}

export function isQuestionSelection(items: unknown): items is ResearchQuestion[] {
  return Array.isArray(items) && items.length >= 1 && items.length <= 3 && items.every(isQuestion)
    && new Set(items.map(questionId)).size === items.length;
}

export function loggedQuestions(entry: ConvictionLogEntry): ResearchQuestion[] {
  const saved = entry.metadata_json?.research_questions;
  return Array.isArray(saved) ? saved.filter(isQuestion) : [];
}

const storageKey = (ticker: string) => "penkeep:research:v1:" + ticker.toUpperCase();

export function editQuestionsHref({ ticker, questions }: CaseResearch) {
  const params = new URLSearchParams({ as_of: questions[0].as_of, edit_questions: "1" });
  return `/research/${encodeURIComponent(ticker)}?${params}#research-questions`;
}

export function saveResearch(research: CaseResearch) {
  try {
    sessionStorage.setItem(storageKey(research.ticker), JSON.stringify({ research, savedAt: Date.now() }));
    return true;
  } catch {
    return false;
  }
}

export function readResearch(ticker: string): CaseResearch | null {
  try {
    const { research, savedAt } = JSON.parse(sessionStorage.getItem(storageKey(ticker)) ?? "{}");
    if (!Number.isFinite(savedAt) || Date.now() - savedAt > 86_400_000 || savedAt > Date.now()
      || research?.ticker !== ticker.toUpperCase() || !isQuestionSelection(research.questions)) return null;
    return research;
  } catch {
    return null;
  }
}

export function clearResearch(ticker: string) {
  try { sessionStorage.removeItem(storageKey(ticker)); } catch { /* Storage may have been disabled since signup. */ }
}

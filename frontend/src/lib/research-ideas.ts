import type { ResearchSnapshot } from "./research-report";

export type IdeaCompany = {
  ticker: string;
  name: string;
  role: string;
  connection: string;
  check: string;
  filing_url?: string;
};

export type ResearchIdea = {
  question: string;
  title: string;
  explanation: string;
  counterpoint: string;
  companies: IdeaCompany[];
  mode: "guide" | "generated";
};

export type SavedIdea = { id: string; idea: ResearchIdea; created_at: string };
export const ideasEndpoint = "/api/research/ideas";
export const ideaPath = "/research/ideas";
export const savedIdeaPath = (id: string) => ideaPath + "?id=" + encodeURIComponent(id);
export const draftPath = (id: string) => ideaPath + "?draft=" + encodeURIComponent(id);

export const examples = [
  "Who supplies the electricity and equipment AI data centres need?",
  "Who earns money when I pay by card?",
  "Why do some companies charge a membership fee?",
];

export function comparisonPath(companies: IdeaCompany[]) {
  const [first, ...others] = companies.map(company => encodeURIComponent(company.ticker));
  return "/research/" + first + "?compare=" + others.join(",") + "&measure=revenue_growth#compare";
}

// Only display a company-wide figure with a matching filing, never a model estimate.
export function ideaFigure(report: ResearchSnapshot, ticker: string) {
  if (report.status !== "available" || report.ticker !== ticker || !report.period_end || report.period === "quarterly") return null;
  const metric = report.metrics.find(m => m.key === "revenue" && Number.isFinite(m.value) && m.unit === "USD");
  if (!metric?.sources.length || !metric.sources.some(s => s.period_end === report.period_end)
      || !metric.sources.every(s => s.url.startsWith("https://www.sec.gov/Archives/"))) return null;
  return { metric, end: report.period_end, sources: [...new Map(metric.sources.map(s => [s.url, s])).values()] };
}

// Keep questions out of URLs and access logs. Back and sign-in restore the same
// result, without a second generation. Blocked tab storage still allows navigation.
type Draft = { id: string; at: number; idea: ResearchIdea };
const draftsKey = "penkeep:idea-drafts:v1";
const pendingKey = "penkeep:save-idea";
let memory: Draft[] = [];

function drafts() {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(draftsKey) ?? "[]");
    if (Array.isArray(parsed)) return validDrafts([...memory, ...parsed]);
  } catch { /* Use the in-memory copy. */ }
  return validDrafts(memory);
}

function validDrafts(items: Draft[]) {
  return items.filter(draft => draft && draft.at <= Date.now() && Date.now() - draft.at < 3_600_000);
}

export function rememberIdea(idea: ResearchIdea) {
  const id = crypto.randomUUID();
  const recent = [{ id, at: Date.now(), idea }, ...drafts().slice(0, 4)];
  try {
    sessionStorage.setItem(draftsKey, JSON.stringify(recent));
    memory = [];
  } catch { memory = recent; }
  return id;
}

export function readIdea(id: string) {
  const idea = drafts().find(draft => draft.id === id)?.idea;
  if (!idea || ![idea.question, idea.title, idea.explanation, idea.counterpoint].every(value => typeof value === "string")
      || !Array.isArray(idea.companies) || idea.companies.length < 2 || idea.companies.length > 3
      || !idea.companies.every(c => c && [c.ticker, c.name, c.role, c.check, c.connection, c.filing_url ?? ""]
        .every(value => typeof value === "string") && /^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(c.ticker))) return null;
  return idea;
}

export function requestIdeaSave(id: string) {
  try {
    if (memory.length || !readIdea(id)) return false;
    sessionStorage.setItem(pendingKey, id);
    return true;
  } catch { return false; }
}

export function ideaSavePreview(next: string | null) {
  if (!next?.startsWith(ideaPath + "?")) return null;
  const params = new URLSearchParams(next.slice(ideaPath.length + 1));
  const id = params.get("draft");
  try {
    if (!id || params.get("save") !== "1" || sessionStorage.getItem(pendingKey) !== id) return null;
    return readIdea(id);
  } catch { return null; }
}

export function takeIdeaSave(id: string) {
  try {
    if (!id || sessionStorage.getItem(pendingKey) !== id) return false;
    sessionStorage.removeItem(pendingKey);
    return true;
  } catch { return false; }
}

export function clearIdeaDrafts() {
  memory = [];
  try {
    sessionStorage.removeItem(draftsKey);
    sessionStorage.removeItem(pendingKey);
  } catch { /* Nothing persisted. */ }
}

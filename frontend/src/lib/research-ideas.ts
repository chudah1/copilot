import type { ResearchSnapshot } from "./research-report";
import type { ResearchQuestion } from "./research-intent";

export type IdeaCompany = {
  ticker: string;
  name: string;
  role: string;
  connection: string;
  check: string;
  cik?: string;
  filing_url?: string;
};

type IdeaSource = { title: string; url: string };

export type ResearchIdea = {
  question: string;
  title: string;
  explanation: string;
  counterpoint: string;
  companies: IdeaCompany[];
} & (
  | { mode: "guide" | "generated"; checked_on?: never; sources?: never; receipt?: string }
  | { mode: "web" | "filing" | "market"; checked_on: string; sources: IdeaSource[]; receipt?: string }
);

export type IdeaTrack = {
  ticker: string;
  reviewed: ResearchQuestion;
  latest?: ResearchQuestion | null;
  checked_at: string;
  failed_at?: string | null;
};
export type SavedIdea = {
  id: string; idea: ResearchIdea; created_at: string; tracks?: IdeaTrack[]; unverified_tickers?: string[];
  next_check?: string | null;
};
export type Selection = { ticker: string; key: string; period: "annual" | "ttm" };
export const ideasEndpoint = "/api/research/ideas";
export const ideaPath = "/research/ideas";
export const savedIdeaPath = (id: string) => ideaPath + "?id=" + encodeURIComponent(id);
export const draftPath = (id: string) => ideaPath + "?draft=" + encodeURIComponent(id);

export function issuer(url?: string | null) {
  const match = /^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/(\d{1,10})\/\d{18}\/[\w.-]+\.html?$/.exec(url ?? "");
  return match?.[1].replace(/^0+/, "");
}

export function matchesIssuer(company: IdeaCompany, cik: string) {
  return (!company.cik || company.cik === cik) && (!company.filing_url || issuer(company.filing_url) === cik);
}

// A cached ticker report may now belong to a different business. Check it
// before showing any figures, examples, or choices for this particular idea.
export function matchesIdeaReport(company: IdeaCompany, report: ResearchSnapshot, track?: IdeaTrack, idea?: ResearchIdea) {
  if (company.ticker !== report.ticker) return false;
  if (report.status !== "available") return true;
  const cik = issuer(report.source_url);
  if (!cik || !matchesIssuer(company, cik) || !Array.isArray(report.metrics)
    || !report.metrics.every(m => Array.isArray(m?.sources) && m.sources.every(s => issuer(s?.url) === cik))) return false;
  if (track && (track.ticker !== company.ticker || issuer(track.reviewed.sources?.[0]?.url) !== cik)) return false;
  if (company.cik || company.filing_url) return true;
  if (idea?.mode === "filing") {
    const sources = idea.sources.filter(s => idea.companies.length === 1 || s.title.startsWith(company.ticker + " · "));
    return sources.length > 0 && sources.every(s => issuer(s.url) === cik);
  }
  // An old outline without a filing or a track has only its registered name.
  const nameKey = (value: string) => value.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const name = nameKey(company.name);
  return !!track || (!!name && name === nameKey(report.company_name ?? ""));
}

// Only the client-side workspace selection changes. Replace the draft in
// history so Back doesn't reopen a copy of an idea the user just saved.
export function showSavedIdea(id: string, configure = false) {
  window.history.replaceState(null, "", savedIdeaPath(id) + (configure ? "&configure=1" : ""));
}

export function hasIdeaChange(track: IdeaTrack) {
  return Boolean(track.latest && track.latest.value !== track.reviewed.value);
}

export function ideaFeed(rows: SavedIdea[]) {
  return rows.map(row => {
    const tracks = row.tracks ?? [];
    const changes = tracks.filter(hasIdeaChange);
    const gap = !!row.unverified_tickers?.length || tracks.some(track => track.failed_at || !track.latest);
    return { row, changes, gap, priority: changes.length ? 0 : gap ? 1 : tracks.length ? 2 : 3 };
  }).sort((a, b) => a.priority - b.priority);
}

const supported = ["revenue_growth", "revenue", "net_income", "operating_margin", "operating_cash_flow", "free_cash_flow"];

// Keep the previous selection even if its filings are temporarily unavailable.
// A different period is a different baseline, even for the same metric.
export function trackOptions(ticker: string, report?: ResearchSnapshot, track?: IdeaTrack) {
  const options: ResearchQuestion[] = [];
  if (report?.ticker === ticker && report.status === "available" && Array.isArray(report.metrics) && report.period_end && report.period !== "quarterly") {
    for (const key of supported) {
      const metric = report.metrics.find(item => item?.key === key);
      if (!metric || metric.value === null || !Number.isFinite(metric.value)
        || !Array.isArray(metric.sources) || !metric.sources.some(source => source?.period_end === report.period_end)
        || !metric.sources.every(source => source?.url?.startsWith("https://www.sec.gov/Archives/"))) continue;
      options.push({ ...metric, value: metric.value, period: report.period, period_end: report.period_end, as_of: report.as_of });
    }
  }
  if (track && !options.some(item => item.key === track.reviewed.key && item.period === track.reviewed.period)) {
    options.unshift(track.latest ?? track.reviewed);
  }
  return options;
}

export const examples = [
  "Why is everyone suddenly interested in nuclear energy?",
  "Who supplies the electricity and equipment AI data centres need?",
  "Who earns money when I pay by card?",
  "What was Apple’s latest annual revenue?",
];

export function comparisonPath(companies: IdeaCompany[]) {
  const [first, ...others] = companies.map(company => encodeURIComponent(company.ticker));
  if (!others.length) return "/research/" + first;
  return "/research/" + first + "?compare=" + others.join(",") + "&measure=revenue_growth#compare";
}

// Only display a company-wide figure with a matching filing, never a model estimate.
export function ideaFigure(report: ResearchSnapshot, ticker: string) {
  if (report.status !== "available" || report.ticker !== ticker || !report.period_end || report.period === "quarterly") return null;
  if (!Array.isArray(report.metrics)) return null;
  const metric = report.metrics.find(m => m?.key === "revenue" && Number.isFinite(m.value) && m.unit === "USD");
  if (!Array.isArray(metric?.sources) || !metric.sources.some(s => s?.period_end === report.period_end)
      || !metric.sources.every(s => s?.url?.startsWith("https://www.sec.gov/Archives/"))) return null;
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

// Stored drafts are editable in the browser. Only link to public HTTPS hosts,
// and never accept an arbitrary website as an SEC filing.
function validSource(source: IdeaSource, mode: ResearchIdea["mode"]) {
  if (!source || typeof source.title !== "string" || !source.title.trim() || source.title.length > 300
      || typeof source.url !== "string" || source.url.length > 2048 || /[\s\\\p{Cc}]/u.test(source.url)) return false;
  if (mode === "market") return source.url === "https://www.alphavantage.co/documentation/#dailyadj";
  if (mode === "filing") return /^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\/\d{1,10}\/\d{18}\/[\w.-]+\.html?$/.test(source.url);
  if (!/^https:\/\/(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?=[/?#]|$)/.test(source.url)) return false;
  try {
    return !/\.(?:localhost|local|internal|lan|home|invalid)$/.test(new URL(source.url).hostname);
  } catch { return false; }
}

export function validIdea(idea: ResearchIdea) {
  if (!idea || ![idea.question, idea.title, idea.explanation, idea.counterpoint].every(value => typeof value === "string")
      || (idea.receipt !== undefined && typeof idea.receipt !== "string")
      || !Array.isArray(idea.companies) || idea.companies.length < 1 || idea.companies.length > 3
      || !idea.companies.every(c => c && (c.cik === undefined || (typeof c.cik === "string" && /^[1-9][0-9]{0,9}$/.test(c.cik)))
        && [c.ticker, c.name, c.role, c.check, c.connection, c.filing_url ?? ""]
        .every(value => typeof value === "string") && /^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(c.ticker))) return false;
  if (idea.mode === "guide" || idea.mode === "generated") return !idea.sources && !idea.checked_on;
  const day = idea.checked_on;
  return (idea.mode === "web" || idea.mode === "filing" || idea.mode === "market")
    && typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day)
    && Number.isFinite(Date.parse(day)) && new Date(day).toISOString().startsWith(day)
    && Array.isArray(idea.sources) && idea.sources.length >= 1 && idea.sources.length <= (idea.mode === "market" ? 1 : 6)
    && idea.sources.every(source => validSource(source, idea.mode));
}

export function readIdea(id: string) {
  const idea = drafts().find(draft => draft.id === id)?.idea;
  return idea && validIdea(idea) ? idea : null;
}

// Back and sign-in restore the snapshot. Submitting a dated question again
// always checks the sources afresh, including within the same tab.
export function findIdeaDraft(question: string) {
  const match = drafts().find(draft => draft.idea?.question === question);
  // Older cached outlines can still be read, but they can't be saved as a new verified answer.
  if (match?.idea.mode === "generated" && !match.idea.receipt) return null;
  return match && !match.idea.checked_on && typeof match.id === "string" && readIdea(match.id)?.question === question ? match.id : null;
}

// The API preserves the first saved answer for a question, even if today's
// answer has changed. Don't replace the visible result or its watches.
export function differentSnapshot(current: ResearchIdea, saved: ResearchIdea) {
  if (current.companies.length !== saved.companies.length || current.companies.some((company, i) => {
    const prior = saved.companies[i];
    return company.ticker !== prior.ticker || company.cik !== prior.cik || company.filing_url !== prior.filing_url;
  })) return true;
  if (!current.checked_on && !saved.checked_on) return false;
  const snapshot = (idea: ResearchIdea) => JSON.stringify([
    idea.mode, idea.checked_on, idea.title, idea.explanation, idea.counterpoint,
    idea.sources?.map(s => [s.title, s.url]), idea.companies.map(c => [c.ticker, c.role, c.connection, c.check]),
  ]);
  return snapshot(current) !== snapshot(saved);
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
    const idea = readIdea(id);
    return idea && { ...idea, configure: params.get("configure") === "1" };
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

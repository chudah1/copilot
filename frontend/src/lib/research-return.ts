import { staleCheck } from "./check-receipt.ts";
import { changedFigures, type Follow } from "./following.ts";
import { hasIdeaChange, savedIdeaPath, type SavedIdea } from "./research-ideas.ts";
import { isResearchFinding, validFilingDate, type ResearchQuestion } from "./research-intent.ts";

type Origin = { idea: SavedIdea; company?: never } | { idea?: never; company: Follow };
type Update = { kind: "update"; name: string; prior: ResearchQuestion; latest: ResearchQuestion; checkedAt: string };
export type ResearchReturn = Origin & { question: string; href: string; gap: boolean } & (
  | Update
  | { kind: "saved" | "gap" | "quiet"; checkedAt?: string; name?: never; prior?: never; latest?: never }
);

type Check = {
  name: string; question: string; checkedAt: string; failed: boolean; changed: boolean;
  prior?: ResearchQuestion; latest?: ResearchQuestion | null;
};

function verifiedTime(value: string, now: number) {
  return typeof value === "string" && validFilingDate(value.slice(0, 10)) && value[10] === "T"
    && /(Z|[+-]\d\d:\d\d)$/.test(value) && Date.parse(value) <= now ? value : undefined;
}

function sameMeasure(a: ResearchQuestion, b: ResearchQuestion) {
  return a.key === b.key && a.label === b.label && a.period === b.period && a.unit === b.unit;
}

function compareUpdates(a: Update, b: Update) {
  return Date.parse(b.checkedAt) - Date.parse(a.checkedAt)
    || Number(b.prior.value !== b.latest.value) - Number(a.prior.value !== a.latest.value);
}

// A gap in one figure must not hide a verified change in another.
function summarize(origin: Origin, checks: Check[], now: number): ResearchReturn {
  const { idea, company } = origin;
  const href = idea ? savedIdeaPath(idea.id) : "/research?company=" + encodeURIComponent(company.ticker);
  let question = idea?.idea.question || checks[0]?.question || company?.company_name || company?.ticker || "";
  let gap = !!idea?.unverified_tickers?.length || (!idea && !checks.length);
  let update: (Update & { question: string }) | undefined;
  let checkedAt: string | undefined;
  for (const check of checks) {
    const { prior, latest, name } = check;
    const time = verifiedTime(check.checkedAt, now);
    if (!time || staleCheck(time, now) || check.failed || !prior || !latest
      || !isResearchFinding(prior) || !isResearchFinding(latest)
      || !sameMeasure(prior, latest) || latest.period_end < prior.period_end) {
      if (!gap) {
        checkedAt = time;
        question = check.question;
      }
      gap = true;
      continue;
    }
    if (!gap && (!checkedAt || Date.parse(time) < Date.parse(checkedAt))) checkedAt = time;
    if (check.changed) {
      const candidate = { kind: "update" as const, question: check.question, name, prior, latest, checkedAt: time };
      if (!update || compareUpdates(candidate, update) < 0) update = candidate;
    }
  }
  if (update) return { ...origin, ...update, href, gap };
  return { ...origin, kind: gap ? "gap" : checks.length ? "quiet" : "saved", question, href, gap, checkedAt };
}

const priority = { update: 0, gap: 1, saved: 2, quiet: 2 };

export function chooseResearchReturn(ideas: SavedIdea[], companies: Follow[], now = Date.now()): ResearchReturn | null {
  const candidates = ideas.map(idea => summarize({ idea }, (idea.tracks ?? []).map(track => ({
    name: idea.idea.companies.find(c => c.ticker === track.ticker)?.name || track.ticker,
    question: idea.idea.question, checkedAt: track.checked_at, prior: track.reviewed, latest: track.latest,
    failed: !!track.failed_at || !!idea.unverified_tickers?.includes(track.ticker),
    changed: !!track.reviewed && hasIdeaChange(track),
  })), now));
  for (const company of companies) {
    const changes = changedFigures(company);
    const checks = company.questions.map((q, index) => {
      const prior = company.reviewed[index];
      const latest = company.latest[index];
      return {
        name: company.company_name?.trim() || company.ticker, question: q.question, checkedAt: company.checked_at,
        prior, latest, failed: !!company.failed_at || !prior || !sameMeasure(q, prior),
        changed: changes.some(c => c.prior === prior && c.latest === latest),
      };
    });
    candidates.push(summarize({ company }, checks, now));
  }
  const savedAt = (r: ResearchReturn) => Date.parse((r.idea ?? r.company).created_at) || 0;
  return candidates.sort((a, b) => {
    if (a.kind === "update" && b.kind === "update") return compareUpdates(a, b);
    return priority[a.kind] - priority[b.kind] || savedAt(b) - savedAt(a);
  })[0] ?? null;
}

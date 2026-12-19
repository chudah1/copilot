import type { Round } from "./time-machine.ts";

export const choices = ["Invest", "Keep watching", "Pass"] as const;
export type Call = { choice: typeof choices[number]; note: string; report: Round };
type Reveal = Extract<Round, { step: "final" }>;
export type PracticeEntry = {
  ticker: string;
  company: string;
  revenueLabel: string;
  calls: Pick<Call, "choice" | "note">[];
  reports: { filed: string; url: string; sales: number; profit: number; cash: number }[];
};

export function practiceEntry(calls: Call[], reveal: Reveal): PracticeEntry {
  const reports = [...calls.map(c => c.report), reveal];
  return {
    ticker: reveal.ticker,
    company: reveal.company,
    revenueLabel: reveal.revenueLabel ?? "Sales",
    calls: calls.map(({ choice, note }) => ({ choice, note })),
    reports: reports.map(({ filed, figures }, i) => ({
      filed, url: reveal.sources[i].url, sales: figures[0], profit: figures[1], cash: figures[2],
    })),
  };
}

export const caseKey = (entry: PracticeEntry) => entry.ticker + ":" + entry.reports[0].filed;

function valid(entry: PracticeEntry) {
  return typeof entry?.ticker === "string" && typeof entry.company === "string"
    && typeof entry.revenueLabel === "string"
    && Array.isArray(entry.calls) && entry.calls.length === 2
    && entry.calls.every(c => choices.includes(c?.choice) && typeof c.note === "string" && c.note.length <= 400)
    && Array.isArray(entry.reports) && entry.reports.length === 3
    && entry.reports.every(r => typeof r?.filed === "string" && /^\d{4}-\d{2}-\d{2}$/.test(r.filed)
      && Number.isFinite(Date.parse(r.filed)) && [r.sales, r.profit, r.cash].every(Number.isFinite)
      && typeof r.url === "string" && r.url.startsWith("https://www.sec.gov/Archives/edgar/data/"));
}

export function readJournal(raw: string | null): PracticeEntry[] {
  if (!raw) return [];
  try {
    const items = JSON.parse(raw);
    return Array.isArray(items) ? items.filter(valid) : [];
  } catch {
    return [];
  }
}

export function learningPrompt({ calls, reports, revenueLabel }: PracticeEntry) {
  const [start, next] = reports;
  const changed = calls[0].choice !== calls[1].choice;
  const sales = next.sales - start.sales;
  const cash = next.cash - start.cash;
  if (sales * cash < 0) {
    return revenueLabel + (sales < 0 ? " fell in year one but operating cash flow rose." : " rose in year one but operating cash flow fell.")
      + " Which mattered more to your second call?";
  }
  return changed
    ? "What did you see in the second report that changed your mind?"
    : "What would you have needed to see in the second report to change your mind?";
}

"use client";

import { useState } from "react";
import Link from "next/link";
import useSWRInfinite from "swr/infinite";
import { ChevronDown } from "lucide-react";
import { AppShell } from "@/components/layout/app-shell";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { conditionText, decisionTitle, type JournalEntry, type JournalPage } from "@/lib/decision-journal";
import { positionDecisionTrailHref } from "@/lib/position-links";
import { formatDate } from "@/lib/utils";

const sources = { event_review: "Evidence review", quarterly_review: "Quarterly review", thesis_check_in: "Check-in" };
const answers = { holds: "Still holds", weakened: "Weaker", broken: "No longer holds" };
const filters = { all: "All decisions", pending: "Awaiting check", checked: "Checked" };
type Filter = keyof typeof filters;
const symbol = (ticker: string) => ticker.replace(/(_US)?_EQ$/, "");

function Decision({ entry }: { entry: JournalEntry }) {
  const conditions = entry.conditions.map(conditionText).filter(Boolean);
  const reason = entry.reason || (entry.source === "quarterly_review" ? entry.context : null);
  const context = entry.source === "event_review" || (!entry.answers.length && entry.source === "thesis_check_in")
    ? entry.context : null;
  const next = entry.check_due ? "Awaiting follow-up data" : entry.follow_up_at ? "Next check " + formatDate(entry.follow_up_at) : null;
  return (
    <li className="grid gap-3 py-7 sm:grid-cols-[9rem_minmax(0,1fr)] sm:gap-6">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 sm:block">
        <Link href={positionDecisionTrailHref(encodeURIComponent(entry.ticker))}
          className="font-semibold text-primary underline-offset-4 hover:underline" title={entry.name + " history"}>
          {symbol(entry.ticker)}
        </Link>
        <time dateTime={entry.decided_at} className="text-sm text-muted-foreground sm:mt-1 sm:block">{formatDate(entry.decided_at)}</time>
        <span className="text-sm text-muted-foreground sm:mt-1 sm:block">{sources[entry.source]}</span>
      </div>
      <article className="min-w-0 break-words">
        <h2 className="text-xl font-semibold leading-snug tracking-tight">{decisionTitle(entry)}</h2>
        {entry.note && <p className="mt-2 whitespace-pre-line leading-relaxed">{entry.note}</p>}
        {context && <p className="mt-2 leading-relaxed text-muted-foreground">{context}</p>}
        {entry.answers.map((answer, i) => (
          <div key={i} className="mt-2 leading-relaxed">
            <span className="font-medium">{answers[answer.status]}: </span>{answer.label}
            {answer.note && <p className="text-muted-foreground">{answer.note}</p>}
          </div>
        ))}
        {reason && !entry.note && !context && !entry.answers.length
          ? <p className="mt-2 leading-relaxed">{reason}</p>
          : reason && reason !== context && reason !== entry.note && <details className="group mt-2 text-sm">
            <summary className="inline-flex min-h-10 cursor-pointer items-center gap-1 font-medium text-primary">
              Reason at the time <ChevronDown size={15} className="group-open:rotate-180" />
            </summary>
            <p className="whitespace-pre-line pb-2 leading-relaxed">{reason}</p>
          </details>}
        {(entry.evidence.length > 0 || entry.checked_at) && (
          <div className="mt-4 space-y-3 border-l-2 border-primary/25 pl-4">
            {entry.checked_at && <div>
              <p className="text-sm font-medium text-primary">Position checked {formatDate(entry.checked_at)}</p>
              {conditions.map((text, i) => <p key={i} className="mt-1 leading-relaxed">{text}</p>)}
              {!conditions.length && !entry.evidence.length &&
                <p className="mt-1 text-muted-foreground">No later evidence or comparable figures are linked to this decision.</p>}
            </div>}
            {entry.evidence.map((item, i) => <div key={i}>
              <p className="text-sm font-medium text-primary">Evidence added {formatDate(item.recorded_at)}</p>
              <p className="mt-1 leading-relaxed">{item.fact}{" "}
                {item.source_url && <a className="whitespace-nowrap text-sm text-primary underline underline-offset-4"
                  href={item.source_url} target="_blank" rel="noopener noreferrer">Source ↗</a>}
              </p>
            </div>)}
          </div>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
          {next && <span className="text-muted-foreground">{next}</span>}
          <Link href={positionDecisionTrailHref(encodeURIComponent(entry.ticker))}
            className="font-medium text-primary underline-offset-4 hover:underline">{symbol(entry.ticker)} history →</Link>
        </div>
      </article>
    </li>
  );
}

function Journal() {
  const { sessionVersion } = useAuth();
  const [ticker, setTicker] = useState("");
  const [state, setState] = useState<Filter>("all");
  const { data, error, size, setSize, isValidating, mutate } = useSWRInfinite<JournalPage>(
    (index, prior: JournalPage | null) => {
      if (index && !prior?.next_cursor) return null;
      const params = new URLSearchParams({ state });
      if (ticker) params.set("ticker", ticker);
      if (prior?.next_cursor) params.set("before", prior.next_cursor);
      return ["/api/monitoring/decisions?" + params, sessionVersion];
    },
    ([path]: [string, number]) => api.get<JournalPage>(path),
    { revalidateFirstPage: false, shouldRetryOnError: false },
  );
  const entries = data?.flatMap(page => page.entries) ?? [];
  const tickers = data?.[0]?.tickers ?? [];
  const hasMore = data?.at(-1)?.next_cursor;
  const loadingMore = Boolean(data && size > data.length);
  return (
    <section className="mx-auto max-w-4xl px-4 py-8 sm:px-8 sm:py-12">
      <h1 className="type-title text-3xl sm:text-4xl">Decision journal</h1>
      <p className="mt-2 leading-relaxed text-muted-foreground">What you decided about each position and what happened afterwards.</p>
      {(tickers.length > 0 || ticker || state !== "all") && (
        <div className="mt-7 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-x-5 text-sm" role="group" aria-label="Follow-up status">
            {(Object.keys(filters) as Filter[]).map(value => <button key={value} aria-pressed={state === value}
              className="min-h-11 border-b-2 border-transparent font-medium text-muted-foreground hover:text-foreground aria-pressed:border-primary aria-pressed:text-primary"
              onClick={() => setState(value)}>{filters[value]}</button>)}
          </div>
          <select value={ticker} onChange={e => setTicker(e.target.value)} aria-label="Company"
            className="min-h-11 max-w-full rounded-lg border bg-card px-3 text-base sm:text-sm">
            <option value="">All companies</option>
            {tickers.map(t => <option key={t} value={t}>{symbol(t)}</option>)}
          </select>
        </div>
      )}
      {entries.length > 0 && <ol className="mt-2 divide-y border-y">{entries.map(e => <Decision key={e.id} entry={e} />)}</ol>}
      {error ? <p role="alert" className="py-8">Couldn’t load {entries.length ? "more decisions" : "your journal"}.{" "}
        <button className="font-medium text-primary underline" onClick={() => void mutate()}>Try again</button>
      </p> : !data ? <p role="status" className="py-8 text-muted-foreground">Loading decisions…</p>
        : !entries.length && <div className="mt-6 border-t py-8">
          {ticker || state !== "all" ? <>
            <p>No decisions match these filters.</p>
            <button className="mt-3 font-medium text-primary" onClick={() => { setTicker(""); setState("all"); }}>Clear filters</button>
          </> : <>
            <h2 className="text-xl font-semibold">No decisions recorded yet</h2>
            <p className="mt-2 max-w-lg leading-relaxed text-muted-foreground">When you review evidence or check in on a position, your answer and notes will appear here. Practice rounds stay in Time Machine.</p>
            <Link href="/dashboard" className="mt-4 inline-block font-medium text-primary">Go to portfolio →</Link>
          </>}
        </div>}
      {hasMore && !error && <button className="mt-5 min-h-11 font-medium text-primary" disabled={isValidating}
        onClick={() => void setSize(size + 1)}>{loadingMore ? "Loading…" : "Show older decisions"}</button>}
    </section>
  );
}

export default function JournalPageView() {
  return <AppShell><Journal /></AppShell>;
}

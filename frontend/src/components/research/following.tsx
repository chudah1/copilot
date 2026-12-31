"use client";

import Link from "next/link";
import { ArrowRight, ArrowUpRight, Check, ChevronDown, Plus, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { followingEndpoint as endpoint, useFollowing } from "./use-following";
import { SavedIdeas } from "./saved-ideas";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getErrorMessage } from "@/lib/errors";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { changedFigures, comparedValues, figureUpdate, followingFeed, finishFollow, pendingFollow, prepareFollow, type Follow } from "@/lib/following";
import { metricValue, questionId, saveResearch, type ResearchPeriod, type ResearchQuestion } from "@/lib/research-intent";
import { Button } from "@/components/ui/button";
import { NextCheck } from "./next-check";
import { FollowDigest } from "./follow-digest";
import { ResearchQuestions } from "./research-questions";
import { FollowFigures, figurePeriod } from "./follow-figures";
import styles from "./following.module.css";
import { recordMilestone } from "@/lib/research-timing";
import { recordVisit } from "@/lib/activation";
import { useCheckExposure } from "./use-check-exposure";
import { staleCheck } from "@/lib/check-receipt";

export { useFollowing };

type Change = ReturnType<typeof changedFigures>[number];

function dateText(value: string) {
  return new Date(value.length === 10 ? value + "T00:00:00Z" : value)
    .toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
}

function FilingLinks({ item, label }: { item: ResearchQuestion; label: string }) {
  const sources = new Map(item.sources.map(source => [source.url, source]));
  return <div className={styles.links}>
    {Array.from(sources.values(), (source, i) =>
      <a key={source.url} href={source.url} target="_blank" rel="noreferrer" aria-label={`${label} filing ${i + 1}, filed ${dateText(source.filed_at)}`}>
        Filed {dateText(source.filed_at)} <ArrowUpRight size={13} />
      </a>)}
  </div>;
}

function ComparedFigure({ prior, latest }: Change) {
  const values = comparedValues(prior, latest);
  return <div className={styles.figure}>
    <div className={styles.caption}><span>{latest.label}</span><span>{figureUpdate(prior, latest)}</span></div>
    <p>{latest.question}</p>
    <div className={styles.pair}>
      {[prior, latest].map((item, index) => <div key={index}>
        <span>{index ? "Latest" : "Previous"}</span>
        <strong>{values[index]}</strong>
        <span>{figurePeriod(item)}</span>
        <FilingLinks item={item} label={index ? "Latest" : "Previous"} />
      </div>)}
      <ArrowRight size={17} aria-hidden="true" />
    </div>
  </div>;
}

export function UseResearch({ ticker, questions, compact = false, label }: {
  ticker: string; questions: ResearchQuestion[]; compact?: boolean; label?: string;
}) {
  const router = useRouter();
  const { isAuthenticated, isLoading } = useAuth();
  const [storageError, setStorageError] = useState(false);
  function start() {
    if (!saveResearch({ ticker, questions })) {
      setStorageError(true);
      return;
    }
    const next = "/connect?" + new URLSearchParams({ source: "research", ticker });
    const auth = REGISTRATION_OPEN ? "/register?" : "/login?";
    router.push(isAuthenticated ? next : auth + new URLSearchParams({ next }));
  }
  return <>
    <Button type="button" variant={compact ? "link" : "outline"}
      className={compact ? "h-auto min-h-10 whitespace-normal px-0 text-left" : undefined}
      disabled={isLoading || questions.some(q => !q.question.trim() || q.question.length > 300)} onClick={start}>
      {label ?? ("I own " + ticker + (compact ? " · Add my reason" : ""))}
    </Button>
    {storageError && <p role="alert" className="text-sm text-destructive">Allow storage in this tab to keep your questions while you continue.</p>}
  </>;
}

function FollowCard({ row, changes, inline = false, initiallyOpen = false }: { row: Follow; changes: Change[]; inline?: boolean; initiallyOpen?: boolean }) {
  const { mutate } = useFollowing();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [open, setOpen] = useState(initiallyOpen);
  const [baseline, setBaseline] = useState("");
  const unavailable = !!row.failed_at || staleCheck(row.checked_at);
  const missing = unavailable || row.latest.includes(null);
  const exposure = useCheckExposure(unavailable ? "seen_gap" : changes.length ? "seen_update" : missing ? "seen_gap" : "seen_quiet");
  const expanded = inline || open;
  const path = endpoint + "/" + encodeURIComponent(row.ticker);
  const reportPath = "/research/" + encodeURIComponent(row.ticker);
  async function update(remove: boolean) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (remove) {
        await api.delete(path);
        await mutate(rows => rows?.filter(item => item.ticker !== row.ticker), { revalidate: false });
      } else {
        const saved = await api.post<Follow>(path + "/review", { checked_at: row.checked_at });
        await mutate(rows => rows?.map(item =>
          item.ticker === row.ticker && item.checked_at === row.checked_at ? saved : item
        ), { revalidate: false });
        setBaseline(changes.map(({ latest }) => latest.label + " (" + metricValue(latest) + ")").join(" and "));
      }
    } catch (cause) {
      setError(getErrorMessage(cause, "Couldn’t update this company. Try again."));
      await mutate();
    } finally { setBusy(false); }
  }
  return <article ref={exposure} className={styles.card} aria-label={row.ticker} data-inline={inline}>
    {inline ? <p className={styles.inlineTitle} role="status">Following {row.ticker} · Checking filings daily</p> :
      <div className={styles.row}>
        <Link href={reportPath} className={styles.company} prefetch={false}>
          <strong>{row.ticker} <ArrowUpRight size={14} /></strong><span>{row.company_name}</span>
        </Link>
        <div className={styles.preview}>
          {changes.length ? changes.map(({ prior, latest }, i) => {
            const [before, after] = comparedValues(prior, latest);
            return <div key={i}>
              <span>{latest.label}</span>
              <span>{before} <ArrowRight size={14} /> <strong>{after}</strong></span>
              <small>{figureUpdate(prior, latest)}</small>
            </div>;
          }) : <span>{missing ? "No comparable update" : "No new figures"}</span>}
        </div>
        <div className={styles.rowAction}>
          <span>{unavailable ? "Last verified" : "Checked"} {dateText(row.checked_at)}</span>
          <button aria-expanded={expanded} aria-label={(expanded ? "Close" : changes.length ? "See updates" : "Details") + " for " + row.ticker}
            data-update={changes.length > 0} onClick={() => { setOpen(!open); setConfirm(false); }}>
            {expanded ? "Close" : changes.length ? "See updates" : "Details"} <ChevronDown size={15} />
          </button>
        </div>
      </div>}
    {unavailable && <p className="text-sm text-muted-foreground">The latest check is unavailable. These are the last figures we verified.</p>}
    {expanded && <div className={styles.details}>
      {changes.length ? <>
        <h3>{unavailable ? "Last verified changes" : "New filing updates"}</h3>
        {changes.map((change, index) => <ComparedFigure key={index} {...change} />)}
        <Button size="lg" disabled={busy} onClick={() => void update(false)}><Check /> Mark as read</Button>
      </> : baseline ? <p role="status">Reviewed. We’ll compare the next filing with {baseline}.</p>
        : inline && !missing && <p>No unread updates.</p>}
      <NextCheck saved={row} reviewed={!!baseline} />
      {row.latest.map((q, index) => q && !changes.some(change => change.latest === q) && <div key={index}>
        <div className={styles.current}><span>{q.label} · {dateText(q.period_end)}</span><strong>{metricValue(q)}</strong></div>
        <FilingLinks item={q} label={q.label} />
      </div>)}
      {row.latest.map((q, index) => !q && <p key={index}>No comparable update for {row.questions[index].label.toLowerCase()}.</p>)}
      <details>
        <summary>Original questions and filings ({row.questions.length})</summary>
        <ResearchQuestions questions={row.questions} />
      </details>
      <div className={styles.actions}>
        {!inline && <Link href={reportPath}>Open report <ArrowRight size={14} /></Link>}
        {inline && <Link href="/settings#following-emails">Choose email updates</Link>}
        <UseResearch ticker={row.ticker} questions={row.questions} compact />
        {confirm ? <div className={styles.confirm}>
          <span>Remove {row.ticker} and its questions from Following?</span>
          <button disabled={busy} onClick={() => void update(true)}>Remove</button>
          <button disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
        </div> : <button disabled={busy} onClick={() => setConfirm(true)}>Unfollow</button>}
      </div>
      {error && <p role="alert" className="text-destructive">{error}</p>}
    </div>}
  </article>;
}

export function FollowingList({ full = false, company, includeSavedIdeas = false, featured }: {
  full?: boolean; company?: string; includeSavedIdeas?: boolean; featured?: string;
}) {
  return <>
    {!full && <SavedIdeas updatesOnly={!includeSavedIdeas} featured={featured} />}
    <CompanyList full={full} company={company} />
  </>;
}

function CompanyList({ full, company }: { full: boolean; company?: string }) {
  const { data, error, mutate, isLoading } = useFollowing();
  const [onlyUpdates, setOnlyUpdates] = useState(false);
  const [showAll, setShowAll] = useState(false);
  if (error) return <Button variant="link" onClick={() => void mutate()}>Couldn’t load Following. Retry</Button>;
  if (!data?.length) return isLoading && full ? <p role="status">Loading companies…</p> : null;
  const feed = followingFeed(data);
  const { all, updates } = feed;
  const filtered = onlyUpdates ? updates : all;
  if (company) filtered.sort((a, b) => Number(b.row.ticker === company) - Number(a.row.ticker === company));
  const visible = full || showAll ? filtered : filtered.slice(0, 3);
  return <section className={styles.feed} aria-label="Following">
    <div className={styles.header}>
      <div>
        <h2>Companies you follow <span>{data.length}</span></h2>
        <p role="status">{updates.length ? `${updates.length} ${updates.length === 1 ? "company has" : "companies have"} unread updates.` : "No unread updates."} We check filings daily.</p>
        {full && <Link className="text-sm text-primary underline underline-offset-4" href="/settings#following-emails">Choose email updates</Link>}
      </div>
      <div className={styles.filters} role="group" aria-label="Filter followed companies">
        <button aria-pressed={!onlyUpdates} onClick={() => setOnlyUpdates(false)}>All ({all.length})</button>
        <button aria-pressed={onlyUpdates} onClick={() => setOnlyUpdates(true)}>Updates ({updates.length})</button>
      </div>
    </div>
    <div className={styles.list}>
      {visible.map(({row, changes}) => <FollowCard key={row.ticker + row.checked_at} row={row} changes={changes} initiallyOpen={company === row.ticker} />)}
      {!visible.length && <button className={styles.more} onClick={() => setOnlyUpdates(false)}>Show all followed companies <ArrowRight size={15} /></button>}
      {!full && filtered.length > 3 && <button className={styles.more} onClick={() => setShowAll(!showAll)}>
        {showAll ? "Show fewer" : `Show ${filtered.length - 3} more`} <ChevronDown size={16} />
      </button>}
    </div>
  </section>;
}

export function FollowCompany({ ticker, questions, defaults, historical, period, restoreQuestions }: {
  ticker: string; questions: ResearchQuestion[]; defaults: ResearchQuestion[]; historical: boolean; period?: ResearchPeriod;
  restoreQuestions: (items: ResearchQuestion[]) => void;
}) {
  const { isAuthenticated, isLoading } = useAuth();
  const { data, mutate } = useFollowing();
  const router = useRouter();
  const params = useSearchParams();
  const intent = params.get("follow");
  const started = useRef<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<"tracking" | "updated" | "existing" | "expired" | null>(null);
  const confirmed = result === "tracking" || result === "updated";
  const row = data?.find(item => item.ticker === ticker);
  const follow = useCallback(async (selected: ResearchQuestion[], replace = false) => {
    if (!selected.length) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      if (!isAuthenticated) {
        const next = prepareFollow(ticker, selected, params.get("as_of") ?? "", period);
        recordVisit("follow_auth");
        router.push((REGISTRATION_OPEN ? "/register?" : "/login?") + new URLSearchParams({ next }));
        return;
      }
      const body = { ticker, research: { ticker, questions: selected } };
      const saved = replace ? await api.put<Follow>(endpoint + "/" + ticker, body) : await api.post<Follow>(endpoint, body);
      const different = !replace && (saved.questions.length !== selected.length ||
        selected.some((q, i) => questionId(q) !== questionId(saved.questions[i]) || q.question.trim() !== saved.questions[i].question));
      setResult(different ? "existing" : replace ? "updated" : "tracking");
      if (different) restoreQuestions(selected);
      void mutate(previous => [saved, ...(previous ?? []).filter(item => item.ticker !== ticker)], { revalidate: true });
      if (!replace && !different) recordMilestone("following");
      if (intent) {
        finishFollow(intent);
        const url = new URL(window.location.href);
        if (url.searchParams.get("follow") !== intent) return;
        url.searchParams.delete("follow");
        window.history.replaceState(null, "", url);
      }
      document.getElementById("follow-company")?.scrollIntoView({ block: "nearest" });
    } catch (cause) {
      if (intent && !replace) restoreQuestions(selected);
      setError(getErrorMessage(cause, "We couldn’t save this company. Try again."));
    } finally { setBusy(false); }
  }, [isAuthenticated, intent, mutate, params, period, restoreQuestions, router, ticker]);
  useEffect(() => {
    if (!intent || isLoading || !isAuthenticated || started.current === intent) return;
    const timer = window.setTimeout(() => {
      started.current = intent;
      const selected = pendingFollow(ticker, intent);
      if (selected) void follow(selected);
      else setResult("expired");
    }, 0);
    return () => window.clearTimeout(timer);
  }, [follow, intent, isAuthenticated, isLoading, ticker]);
  const expired = result === "expired" && <p role="status" className="text-sm text-muted-foreground">
    Your selection is no longer available in this tab. Nothing changed. <a className="underline" href="#financials">Choose figures again</a>
  </p>;
  const destination = `/research?company=${encodeURIComponent(ticker)}`;
  if (row) return <div className="space-y-2">
    <form id="follow-research" onSubmit={event => {
      event.preventDefault();
      if (!busy && questions.length && window.confirm("Replace your followed questions and reset their comparisons?")) void follow(questions, true);
    }} />
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {expired}
    {result === "existing" && questions.length > 0 && <p className="text-sm" role="status">
      You already follow {ticker}. We kept your original questions. <a className="underline" href="#research-questions">Review your new selection</a>
    </p>}
    {historical ? <p className="text-sm" role="status">Following {ticker}</p>
      : <>
        <Button variant="outline" size="lg" popoverTarget="following-details">
          <Check /> Following {ticker} <ChevronDown />
        </Button>
        <div popover="auto" id="following-details" className="fixed inset-0 m-auto max-h-[80dvh] w-[min(32rem,92vw)] overflow-auto border border-border bg-card shadow-xl backdrop:bg-black/25">
          <div className="flex items-center justify-between py-1 pl-4 pr-2">
            <h2 className="type-title text-2xl">Your questions</h2>
            <Button variant="ghost" size="icon" aria-label="Close" popoverTarget="following-details" popoverTargetAction="hide"><X /></Button>
          </div>
          <FollowCard row={row} changes={changedFigures(row)} inline />
        </div>
      </>}
    {confirmed && <div role="status" className="space-y-2">
      <span className="sr-only">Following {ticker}</span>
      <FollowFigures questions={row.questions} />
    </div>}
    <div className="flex flex-wrap items-center gap-x-4 sm:justify-end">
      <Link className="inline-flex min-h-10 items-center gap-1 text-sm text-primary" href={destination}>
        {historical ? "See latest figures in Following" : changedFigures(row).length ? "See updates in Following" : "View in Following"} <ArrowRight size={14} />
      </Link>
      {confirmed && !historical && <UseResearch ticker={row.ticker} questions={row.questions} compact />}
    </div>
    {result === "tracking" && <FollowDigest />}
  </div>;
  const tracking = questions.length ? questions : defaults;
  if (intent && !isLoading && isAuthenticated && !error && !result) return <p role="status" className="text-sm">Saving your figures…</p>;
  if (!tracking.length) return expired || null;
  return <form id="follow-research" className="space-y-2" onSubmit={event => {
    event.preventDefault();
    if (!busy && !isLoading) void follow(tracking);
  }}>
    <Button type="submit" size="lg" className="h-11 px-4" loading={busy} disabled={isLoading || questions.some(q => !q.question.trim())}>
      {!busy && <Plus />} Follow {ticker}
    </Button>
    <p className="text-xs leading-relaxed text-muted-foreground">
      Compare {new Intl.ListFormat("en-GB").format(tracking.map(q => q.label.toLowerCase()))} when {ticker} reports again.
    </p>
    {expired}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </form>;
}

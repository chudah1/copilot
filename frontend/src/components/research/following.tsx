"use client";

import Link from "next/link";
import { Check, ChevronDown, Plus, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getErrorMessage } from "@/lib/errors";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { changedFigures, finishFollow, pendingFollow, prepareFollow, type Follow } from "@/lib/following";
import { metricValue, questionId, saveResearch, type ResearchQuestion } from "@/lib/research-intent";
import { Button } from "@/components/ui/button";
import { ResearchQuestions } from "./research-questions";
import { recordMilestone } from "@/lib/research-timing";

const endpoint = "/api/research/following";

export function useFollowing() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  return useSWR<Follow[]>(isAuthenticated && !isLoading ? [endpoint, sessionVersion] : null, () => api.get<Follow[]>(endpoint), {
    shouldRetryOnError: false, revalidateOnFocus: true,
  });
}

function FollowCard({ row, inline = false }: { row: Follow; inline?: boolean }) {
  const router = useRouter();
  const { mutate } = useFollowing();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const changes = changedFigures(row);
  const path = endpoint + "/" + encodeURIComponent(row.ticker);
  async function update(remove: boolean) {
    setBusy(true);
    setError("");
    try {
      if (remove) await api.delete(path);
      else await api.post(path + "/review", { checked_at: row.checked_at });
      await mutate();
    } catch (cause) {
      setError(getErrorMessage(cause, "Couldn’t update this company. Try again."));
    } finally { setBusy(false); }
  }
  function addPosition() {
    if (!saveResearch({ ticker: row.ticker, questions: row.questions })) {
      setError("Enable storage in this tab to carry your questions over.");
      return;
    }
    router.push("/connect?" + new URLSearchParams({ source: "research", ticker: row.ticker }));
  }
  return <article className="space-y-3 border border-border/70 bg-background/75 p-4 text-left">
    <div className="flex flex-wrap items-center justify-between gap-2">
      {inline ? <span role="status" className="text-sm font-medium text-primary">Following {row.ticker} · Checking filings daily</span>
        : <Link className="font-medium text-primary underline underline-offset-4" href={`/research/${row.ticker}`}>{row.ticker} · {row.company_name}</Link>}
      <span className="text-xs text-muted-foreground">Checked {new Date(row.checked_at).toLocaleDateString("en-GB", { dateStyle: "medium" })}</span>
    </div>
    {changes.length ? <div className="space-y-2 text-sm">
      <h3 className="font-medium">Since your last review</h3>
      {changes.map(({ prior, latest }, i) => <div key={i}>
        <p>{latest.question}</p>
        <p>{latest.label}: {metricValue(prior)} ({prior.period_end}) → {metricValue(latest)} ({latest.period_end}){prior.value === latest.value && " · Unchanged in the new period"}</p>
        <div className="flex flex-wrap gap-x-3 text-xs text-primary">
          {[prior, latest].map((q, j) => q.sources.map((s, k) => <a key={k} href={s.url} target="_blank" rel="noreferrer" className="underline">
            {j ? "Latest" : "Previous"} filing · {s.filed_at} ↗
          </a>))}
        </div>
      </div>)}
      <Button variant="outline" disabled={busy} onClick={() => void update(false)}>Mark reviewed</Button>
    </div> : !row.latest.includes(null) && <p className="text-sm text-muted-foreground">No changes to your figures at the last check.</p>}
    {row.latest.map((q, index) => !q && <p key={index} className="text-sm">No comparable update for {row.questions[index].label.toLowerCase()}.</p>)}
    <details>
      <summary className="cursor-pointer text-sm text-primary">Original questions and filings ({row.questions.length})</summary>
      <ResearchQuestions questions={row.questions} />
    </details>
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
      <button className="py-2 text-primary underline" onClick={addPosition}>I own {row.ticker} · Use this research</button>
      {confirm ? <>
        <span>Remove from Following, including these questions?</span>
        <button className="py-2 text-destructive underline" disabled={busy} onClick={() => void update(true)}>Remove</button>
        <button disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
      </> : <button className="py-2 text-muted-foreground underline" onClick={() => setConfirm(true)}>Unfollow</button>}
    </div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </article>;
}

export function FollowingList() {
  const { data, error, mutate } = useFollowing();
  if (error) return <Button variant="link" onClick={() => void mutate()}>Couldn’t load Following. Retry</Button>;
  if (!data?.length) return null;
  return <section className="space-y-3 text-left" aria-label="Following">
    <h2 className="font-display text-2xl italic">Following · {data.length}</h2>
    <p className="text-sm text-muted-foreground">We check filings daily. Changes appear here, separate from your portfolio.</p>
    {data.slice().sort((a, b) => changedFigures(b).length - changedFigures(a).length)
      .map(row => <FollowCard key={row.ticker} row={row} />)}
  </section>;
}

export function FollowCompany({ ticker, questions, defaults, historical, restoreQuestions }: {
  ticker: string; questions: ResearchQuestion[]; defaults: ResearchQuestion[]; historical: boolean;
  restoreQuestions: (items: ResearchQuestion[]) => void;
}) {
  const { isAuthenticated, isLoading } = useAuth();
  const { data, mutate } = useFollowing();
  const router = useRouter();
  const params = useSearchParams();
  const intent = params.get("follow");
  const started = useRef(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [alreadyFollowing, setAlreadyFollowing] = useState(false);
  const row = data?.find(item => item.ticker === ticker);
  const follow = useCallback(async (selected: ResearchQuestion[], replace = false) => {
    setBusy(true);
    setError("");
    try {
      if (!isAuthenticated) {
        const next = prepareFollow(ticker, selected, params.get("as_of") ?? "");
        router.push((REGISTRATION_OPEN ? "/register?" : "/login?") + new URLSearchParams({ next }));
        return;
      }
      const body = { ticker, research: selected.length ? { ticker, questions: selected } : undefined };
      const saved = replace ? await api.put<Follow>(endpoint + "/" + ticker, body) : await api.post<Follow>(endpoint, body);
      const different = !replace && selected.length > 0 && (saved.questions.length !== selected.length ||
        selected.some((q, i) => questionId(q) !== questionId(saved.questions[i]) || q.question.trim() !== saved.questions[i].question));
      setAlreadyFollowing(different);
      if (different) restoreQuestions(selected);
      await mutate(previous => [saved, ...(previous ?? []).filter(item => item.ticker !== ticker)], { revalidate: true });
      recordMilestone("following");
      document.getElementById("follow-company")?.scrollIntoView({ block: "nearest" });
      if (intent) {
        finishFollow();
        const url = new URL(window.location.href);
        url.searchParams.delete("follow");
        window.history.replaceState(null, "", url);
      }
    } catch (cause) {
      setError(getErrorMessage(cause, "We couldn’t save this company. Try again."));
    } finally { setBusy(false); }
  }, [isAuthenticated, intent, mutate, params, restoreQuestions, router, ticker]);
  useEffect(() => {
    if (!intent || isLoading || !isAuthenticated || started.current) return;
    const selected = pendingFollow(ticker, intent);
    if (selected === null) return;
    const timer = window.setTimeout(() => {
      started.current = true;
      void follow(selected);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [follow, intent, isAuthenticated, isLoading, ticker]);
  if (row) return <div className="space-y-2">
    <form id="follow-research" onSubmit={event => {
      event.preventDefault();
      if (!busy && questions.length && window.confirm("Replace your followed questions and reset their comparisons?")) void follow(questions, true);
    }} />
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {alreadyFollowing && questions.length > 0 && <p className="text-sm" role="status">
      You already follow {ticker}. We kept your original questions. <a className="underline" href="#research-questions">Review your new selection</a>
    </p>}
    {historical ? <p className="text-sm" role="status">Following {ticker}. <Link className="underline" href="/research">See the latest figures in Following</Link></p>
      : <>
        <Button variant="outline" size="lg" popoverTarget="following-details">
          <Check /> Following {ticker} <ChevronDown />
        </Button>
        <div popover="auto" id="following-details" className="fixed inset-0 m-auto max-h-[80dvh] w-[min(32rem,92vw)] overflow-auto border border-border bg-card shadow-xl backdrop:bg-black/25">
          <div className="flex items-center justify-between py-1 pl-4 pr-2">
            <h2 className="font-display text-2xl italic">Your questions</h2>
            <Button variant="ghost" size="icon" aria-label="Close" popoverTarget="following-details" popoverTargetAction="hide"><X /></Button>
          </div>
          <FollowCard row={row} inline />
        </div>
        {changedFigures(row).length > 0 && <button popoverTarget="following-details" className="block text-sm text-primary underline">Review changes</button>}
      </>}
  </div>;
  if (!defaults.length && !intent && !questions.length) return null;
  return <form id="follow-research" className="space-y-2" onSubmit={event => {
    event.preventDefault();
    if (!busy && !isLoading) void follow((intent && pendingFollow(ticker, intent)) || (questions.length ? questions : defaults));
  }}>
    <Button type="submit" size="lg" className="h-11 px-4" loading={busy} disabled={isLoading || questions.some(q => !q.question.trim())}>
      {!busy && <Plus />} Follow {ticker}
    </Button>
    <p className="text-xs text-muted-foreground">{questions.length ? `Track ${questions.length} selected figure${questions.length === 1 ? "" : "s"}.` : "Track new filings."}</p>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </form>;
}

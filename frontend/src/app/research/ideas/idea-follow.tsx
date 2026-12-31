"use client";

import { ArrowRight, ArrowUpRight, Bell, ChevronDown, Settings2 } from "lucide-react";
import Link from "next/link";
import { useCheckExposure } from "@/components/research/use-check-exposure";
import { staleCheck } from "@/lib/check-receipt";
import { NextCheck } from "@/components/research/next-check";
import { ideaEmail, IdeaEmailPreference, useResearchPreferences } from "@/components/research/idea-email";
import { useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { dateLabel } from "@/components/research/annual-trends";
import { figurePeriod } from "@/components/research/follow-figures";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { comparedValues } from "@/lib/following";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { fetchReport } from "@/lib/report-request";
import {
  differentSnapshot, draftPath, hasIdeaChange, ideasEndpoint, matchesIdeaReport, requestIdeaSave, savedIdeaPath, showSavedIdea, trackOptions,
  type IdeaCompany, type IdeaTrack, type ResearchIdea, type SavedIdea, type Selection,
} from "@/lib/research-ideas";
import { metricValue, type ResearchQuestion } from "@/lib/research-intent";
import { reportPath, type ResearchSnapshot } from "@/lib/research-report";
import { ExampleUpdate } from "./example-update";
import styles from "./idea-follow.module.css";

export function useIdeaReport(idea: ResearchIdea, index: number, tracks?: IdeaTrack[]) {
  const company = idea.companies[index];
  const { data, error, isLoading, mutate } = useSWR<ResearchSnapshot>(company ? reportPath(company.ticker) : null, fetchReport, {
    shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 30_000,
  });
  const track = tracks?.find(t => t.ticker === company?.ticker);
  const mismatch = !!data && (!company || !matchesIdeaReport(company, data, track, idea));
  return { data: mismatch ? undefined : data, mismatch, error, isLoading, mutate };
}

export type IdeaReport = ReturnType<typeof useIdeaReport>;

const optionId = (q: ResearchQuestion) => q.period + ":" + q.key;

export function PreviousAnswer({ row }: { row: SavedIdea }) {
  return <p role="status" className={styles.help}>
    You saved a different answer on {dateLabel(row.created_at.slice(0, 10))}. Your saved idea hasn’t changed.{" "}
    <Link className="underline underline-offset-4" href={savedIdeaPath(row.id)}>Open saved answer</Link>
  </p>;
}

function Picker({ company, track, report, options, selected, value, change, optional }: {
  company: IdeaCompany; track?: IdeaTrack; report: IdeaReport;
  options: ResearchQuestion[]; selected?: ResearchQuestion;
  value: string; change: (value: string) => void; optional: boolean;
}) {
  return <div className={styles.picker}>
    <div>
      <strong>{company.name}</strong>
      <span>{selected?.question || company.role}</span>
    </div>
    {options.length ? <div>
      <select aria-label={"Figure for " + company.name} value={value} onChange={e => change(e.target.value)}>
        {options.map(q => <option key={optionId(q)} value={optionId(q)}>
          {q.label}{options.some(other => other.key === q.key && other.period !== q.period)
            ? q.period === "annual" ? " (annual)" : " (12 months)" : ""}
        </option>)}
        {optional && <option value="">Don’t follow</option>}
      </select>
      {selected && <span aria-live="polite">{metricValue(selected)} · {figurePeriod(selected)}</span>}
      {track && selected && (report.error || report.data?.status !== "available") && <span>Showing your last saved figure.</span>}
    </div> : <div className={styles.missing}>
      {report.mismatch ? "We couldn’t match these filings to the saved company." : report.isLoading ? "Checking filings…" : <>
        No figures available. <button type="button" onClick={() => void report.mutate()}>Retry</button>
      </>}
    </div>}
  </div>;
}

function FollowForm({ idea, reports, saved, close, apply, busy, setBusy }: {
  idea: ResearchIdea; reports: IdeaReport[]; saved?: SavedIdea; close: () => void; apply: (row: SavedIdea) => void;
  busy: boolean; setBusy: (busy: boolean) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [stopping, setStopping] = useState(false);
  const [previous, setPrevious] = useState<SavedIdea>();
  const [error, setError] = useState("");
  const { data: prefs, error: settingsError } = useResearchPreferences();
  const email = prefs?.email_enabled && !settingsError ? ideaEmail(prefs) : "app";
  const tracks = saved?.tracks ?? [];
  const paused = saved?.unverified_tickers ?? [];
  const editing = tracks.length > 0 || paused.length > 0;
  const companies = idea.companies;
  const single = companies.length === 1;
  const choices = companies.map((company, index) => {
    const track = tracks.find(item => item.ticker === company.ticker);
    const report = reports[index];
    const options = paused.includes(company.ticker) ? [] : trackOptions(company.ticker, report.data, track);
    const defaultValue = track ? optionId(track.reviewed) : !editing && options.length ? optionId(options[0]) : "";
    const value = values[company.ticker] ?? defaultValue;
    return { company, track, report, value, options, selected: options.find(q => optionId(q) === value) };
  });
  const selections: Selection[] = choices.flatMap(({ company, selected }) =>
    selected && selected.period !== "quarterly" ? [{ ticker: company.ticker, key: selected.key, period: selected.period }] : []);
  const changed = paused.length > 0 || choices.some(({ track, value }) => value !== (track ? optionId(track.reviewed) : ""));
  const loading = choices.some(({ report }) => report.isLoading);
  const editLabel = single ? "Edit figure" : "Edit figures";
  const selectionHint = single ? "Choose a figure to follow." : "Choose a figure for each company you want to follow.";

  async function submit() {
    if (busy) return;
    setBusy(true);
    setError("");
    let row = saved;
    try {
      if (!row) {
        row = await api.post<SavedIdea>(ideasEndpoint, { idea });
        if (differentSnapshot(idea, row.idea)) {
          setPrevious(row);
          return;
        }
        // A repeat question returns the original snapshot. Never overwrite its watches.
        if (row.tracks?.length || row.unverified_tickers?.length) {
          apply(row);
          return;
        }
      }
      const path = ideasEndpoint + "/" + row.id + "/follow";
      const next = stopping ? await api.delete<SavedIdea>(path) : await api.put<SavedIdea>(path, { selections });
      apply(next);
    } catch (cause) {
      setError((!saved && row ? "Idea saved. " : "") + (cause instanceof Error ? cause.message : "We couldn’t update your figures. Try again."));
    } finally { setBusy(false); }
  }

  return <DialogContent className="max-h-[90dvh] overflow-y-auto p-5 sm:max-w-xl sm:p-7" showCloseButton={!busy}>
    <DialogTitle className="pr-9 font-sans text-2xl font-semibold tracking-tight">
      {stopping ? "Stop following this idea?" : paused.length ? "Manage follow" : editing ? editLabel : "Follow this idea"}
    </DialogTitle>
    <DialogDescription className="leading-relaxed">
      {stopping ? "Your research stays saved. We’ll stop checking filings for this idea only."
        : paused.length ? `We couldn’t verify ${paused.join(", ")}. Saving changes removes paused checks. Your research stays saved.`
        : selectionHint + " We’ll check filings daily and show changes in Research."}
    </DialogDescription>
    {!stopping && <>
      <fieldset disabled={busy}>{choices.filter(choice => !paused.includes(choice.company.ticker)).map(choice =>
        <Picker key={choice.company.ticker} {...choice} optional={!single}
          change={next => setValues(current => ({ ...current, [choice.company.ticker]: next }))} />)}</fieldset>
      <p className={styles.help} role="status">{!loading && !selections.length
        ? paused.length && single ? "Stop following to remove this check."
        : editing ? "Choose at least one figure, or stop following this idea." : "You need at least one available figure to follow this idea."
        : editing ? "Changing a figure starts a new comparison for that company."
        : (saved ? "" : "This also saves your idea. ") + "Each figure covers the whole business."}
        {!!selections.length && email === "changes" && " We’ll email you when figures change."}
        {!!selections.length && email === "digest" && prefs?.digest_frequency !== "none" && " Your digest will include updates."}</p>
    </>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {previous && <PreviousAnswer row={previous} />}
    <div className={styles.buttons}>
      {editing && !stopping && <button disabled={busy} className={styles.stop} onClick={() => { setError(""); setStopping(true); }}>Stop following</button>}
      <Button variant="ghost" disabled={busy} onClick={() => stopping ? setStopping(false) : close()}>Cancel</Button>
      <Button loading={busy} variant={stopping ? "destructive" : "default"} onClick={submit}
        disabled={!!previous || (!stopping && (!changed || loading || selections.length === 0))}>
        {stopping ? "Stop following" : editing ? "Save changes" : "Start following"}
      </Button>
    </div>
  </DialogContent>;
}

function Sources({ current, prior }: { current: ResearchQuestion; prior?: ResearchQuestion }) {
  const sources = [...new Map([...current.sources, ...(prior?.sources ?? [])]
    .filter(s => s.url.startsWith("https://www.sec.gov/Archives/")).map(s => [s.url, s])).values()];
  if (!sources.length) return null;
  return <details className={styles.sources}>
    <summary>Filings <ChevronDown size={13} /></summary>
    {sources.map(source => <a key={source.url} href={source.url} target="_blank" rel="noreferrer">
      {dateLabel(source.filed_at)} <ArrowUpRight size={13} />
    </a>)}
  </details>;
}

function TrackedRow({ company, track }: { company: IdeaCompany; track: IdeaTrack }) {
  const { reviewed, latest } = track;
  const current = latest ?? reviewed;
  const changed = hasIdeaChange(track);
  const [before, after] = comparedValues(reviewed, current);
  const revised = changed && reviewed.period_end === current.period_end;
  const missing = track.failed_at || !latest || staleCheck(track.checked_at);
  const exposure = useCheckExposure(missing ? "seen_gap" : changed ? "seen_update" : "seen_quiet");
  return <article ref={exposure} className={styles.row}>
    <div>
      <a className={styles.name} href={"#company-" + company.ticker}>{company.name}</a>
      <span>{current.label} · {revised ? figurePeriod(current) : current.period === "annual" ? "Financial year" : "12 months"}</span>
    </div>
    <div className={styles.figures}>
      {changed && <>
        <div><strong>{before}</strong><span>{revised ? "Previous" : dateLabel(reviewed.period_end)}</span></div>
        <ArrowRight size={15} aria-label="changed to" />
      </>}
      <div>
        <strong>{after}</strong>
        <span>{revised ? "Revised" : dateLabel(current.period_end)}</span>
      </div>
    </div>
    <div className={styles.proof}>
      <span>Checked {dateLabel(track.checked_at.slice(0, 10))}</span>
      <Sources current={current} prior={changed ? reviewed : undefined} />
    </div>
    {missing && <p className={styles.gap}>
      We couldn’t verify the latest filing. This is the last figure we could confirm.
    </p>}
    {changed && <p className={styles.check}><strong>Revisit:</strong> {company.check}</p>}
  </article>;
}

export function IdeaFollow({ idea, draft, reports, saved, startOpen = false }: {
  idea: ResearchIdea; draft: string; reports: IdeaReport[]; saved?: SavedIdea; startOpen?: boolean;
}) {
  const { sessionVersion, isAuthenticated } = useAuth();
  const { mutate } = useSWRConfig();
  const [open, setOpen] = useState(startOpen && !saved?.tracks?.length);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [reviewed, setReviewed] = useState(false);
  const tracks = saved?.tracks ?? [];
  const changes = tracks.filter(hasIdeaChange);
  const paused = saved?.unverified_tickers ?? [];
  const hasGaps = paused.length > 0 || tracks.some(t => t.failed_at || !t.latest || staleCheck(t.checked_at));
  const following = tracks.length > 0 || paused.length > 0;
  const single = idea.companies.length === 1;

  function toggle(value: boolean) {
    if (busy) return;
    setOpen(value);
    if (startOpen && saved) showSavedIdea(saved.id);
  }

  function apply(next: SavedIdea) {
    setOpen(false);
    setError("");
    void mutate([ideasEndpoint, next.id, sessionVersion], next, { revalidate: false });
    void mutate([ideasEndpoint, sessionVersion], (rows: SavedIdea[] | undefined) =>
      rows?.some(row => row.id === next.id) ? rows.map(row => row.id === next.id ? next : row) : undefined);
    if (!saved || startOpen) showSavedIdea(next.id);
  }

  async function review() {
    if (!saved || busy) return;
    setBusy(true);
    setError("");
    try {
      const items = changes.map(({ ticker, checked_at }) => ({ ticker, checked_at }));
      apply(await api.post<SavedIdea>(ideasEndpoint + "/" + saved.id + "/review", { items }));
      const baselines = changes.map(t => t.ticker + " " + t.latest!.label.toLowerCase() + " (" + metricValue(t.latest!) + ")");
      setFeedback("Reviewed. We’ll compare the next filing with " + baselines.join(" and ") + ".");
      setReviewed(true);
    } catch {
      setError("We couldn’t confirm the review. Check the latest figures and try again.");
      void mutate([ideasEndpoint, saved.id, sessionVersion]);
      void mutate([ideasEndpoint, sessionVersion]);
    } finally { setBusy(false); }
  }

  const configure = <Dialog open={open} onOpenChange={toggle}>
    <button className={following ? styles.edit : styles.follow} disabled={busy} onClick={() => toggle(true)} aria-haspopup="dialog">
      {following ? <><Settings2 size={16} /> {paused.length ? "Manage follow" : single ? "Edit figure" : "Edit figures"}</> : <><Bell size={16} /> Follow idea</>}
    </button>
    {open && <FollowForm idea={idea} reports={reports} saved={saved} busy={busy} setBusy={setBusy} close={() => toggle(false)}
      apply={row => {
        setReviewed(false);
        setFeedback(row.tracks?.length ? "We’ll check filings daily and show changes here." : "Stopped following. Your idea is still saved.");
        apply(row);
      }} />}
  </Dialog>;
  if (!following) return <><div className={styles.start}>
    <div>
      <strong>See what changes</strong>
      <p role="status">{feedback || (single ? "Choose a figure and we’ll check it daily against new filings." : saved
        ? "Your idea is saved. Follow figures to see when they change."
        : "Save this idea for later, or follow it for daily checks on the figures you choose.")}</p>
    </div>
    <div className={styles.choices}>
      <ExampleUpdate companies={idea.companies} reports={reports} />
      {isAuthenticated ? configure : <Link className={styles.follow} prefetch={false}
        href={(REGISTRATION_OPEN ? "/register" : "/login") + "?next=" + encodeURIComponent(draftPath(draft) + "&save=1&configure=1")}
        onNavigate={event => {
          if (!requestIdeaSave(draft)) {
            event.preventDefault();
            setError("Allow storage in this tab to keep your idea while you sign in.");
          }
        }}>Follow idea <ArrowRight size={15} /></Link>}
    </div>
    {error && <p role="alert">{error}</p>}
  </div>
    {saved?.next_check && <NextCheck saved={saved} />}
  </>;
  return <section className={styles.watch} aria-label="Following this idea">
    <div className={styles.heading}>
      <h2>{!tracks.length ? "Following paused" : changes.length ? "What changed" : single ? "Figure you follow" : "Figures you follow"}</h2>
      {configure}
    </div>
    {!!paused.length && <p role="status" className={styles.gap}>
      Checks paused for {paused.join(", ")}. We couldn’t confirm that the filings belong to the company you saved.
    </p>}
    {!!tracks.length && <p role="status" className={styles.help}>
      {changes.length ? "After your review, we’ll use the latest results for the next comparison."
        : reviewed ? feedback : hasGaps ? "We couldn’t check all the latest results." : feedback || "No change from what you saved."}
    </p>}
    <div className={styles.table}>
      {[...changes, ...tracks.filter(t => !hasIdeaChange(t))].map(track => {
        const company = idea.companies.find(c => c.ticker === track.ticker);
        return company && <TrackedRow key={track.ticker} company={company} track={track} />;
      })}
    </div>
    <div className={styles.foot}>
      <IdeaEmailPreference key={sessionVersion} />
      {!!changes.length && <Button loading={busy} onClick={review}>
        {changes.length > 1 ? "Mark all as reviewed" : "Mark as reviewed"}
      </Button>}
    </div>
    {saved && <NextCheck saved={saved} reviewed={reviewed} />}
    {error && <p role="alert">{error}</p>}
  </section>;
}

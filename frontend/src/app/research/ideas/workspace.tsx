"use client";

import { ArrowLeft, ArrowRight, ArrowUpRight, Bookmark, Check } from "lucide-react";
import Link from "next/link";
import { startSavedComparison } from "@/lib/saved-comparison";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { dateLabel } from "@/components/research/annual-trends";
import { IdeaSearch } from "@/components/research/idea-search";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { IdeaFollow, PreviousAnswer, useIdeaReport, type IdeaReport } from "./idea-follow";
import { IdeaCase } from "./idea-case";
import { metricValue } from "@/lib/research-intent";
import {
  comparisonPath, differentSnapshot, draftPath, ideaFigure, ideaPath, ideasEndpoint, readIdea, requestIdeaSave,
  savedIdeaPath, showSavedIdea, takeIdeaSave, validIdea, type IdeaCompany, type IdeaTrack, type ResearchIdea, type SavedIdea,
} from "@/lib/research-ideas";
import styles from "./ideas.module.css";

const answerLabel = {
  guide: "Research guide", generated: "AI-generated research outline",
  web: "AI news summary", filing: "SEC filings", market: "Last reported close",
};

function CompanyFigure({ ticker, report }: { ticker: string; report: IdeaReport }) {
  const { data, error, isLoading } = report;
  if (report.mismatch) return <p className={styles.note}>We couldn’t match the latest filings to this company.</p>;
  const figure = data && ideaFigure(data, ticker);
  if (!figure) return <p className={styles.note}>
    {isLoading ? "Checking filings…" : error ? "Couldn’t load figures." : "No comparable sales figure available."}
  </p>;
  const { metric, end, sources } = figure;
  return <div className={styles.figure}>
    <span>{metric.label}</span>
    <strong>{metricValue(metric)}</strong>
    <span>{data?.period === "annual" ? "Year" : "12 months"} to {dateLabel(end)}</span>
    <details>
      <summary>Source {sources.length > 1 ? "filings" : "filing"}</summary>
      {sources.map(source => <a key={source.url} href={source.url} target="_blank" rel="noreferrer">
        Filed {dateLabel(source.filed_at)} <ArrowUpRight size={13} />
      </a>)}
    </details>
  </div>;
}

function Business({ company, report, track, single }: {
  company: IdeaCompany; report: IdeaReport; track?: IdeaTrack; single: boolean;
}) {
  const { ticker, name, connection, role, check, filing_url } = company;
  return <article id={"company-" + ticker} className={styles.company}>
    <div>
      <h3>{single || report.mismatch ? name : <Link href={"/research/" + encodeURIComponent(ticker)} prefetch={false}>
        {name} <ArrowRight size={17} />
      </Link>}</h3>
      <span className={styles.note}>{ticker}</span>
    </div>
    <div>
      <h4>{role}</h4>
      <p>{connection}</p>
      <p className={styles.check}><strong>What to check: </strong>{check}</p>
      <div className="flex flex-wrap items-center gap-x-5">
        {filing_url?.startsWith("https://www.sec.gov/Archives/edgar/data/") &&
          <a className={styles.link} href={filing_url} target="_blank" rel="noreferrer">Read the annual report <ArrowUpRight size={14} /></a>}
        {!report.mismatch && <IdeaCase company={company} report={report.data} track={track} />}
      </div>
    </div>
    <CompanyFigure ticker={ticker} report={report} />
  </article>;
}

function SaveAction({ idea, draft, saved }: { idea: ResearchIdea; draft: string; saved?: SavedIdea }) {
  const router = useRouter();
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const { mutate } = useSWRConfig();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [previous, setPrevious] = useState<SavedIdea>();
  const params = useSearchParams();
  const resume = params.get("save") === "1";
  const configure = params.get("configure") === "1";

  const save = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const row = await api.post<SavedIdea>(ideasEndpoint, { idea });
      void mutate([ideasEndpoint, sessionVersion]);
      if (differentSnapshot(idea, row.idea)) {
        setPrevious(row);
        setBusy(false);
        return;
      }
      showSavedIdea(row.id, configure && !row.tracks?.length);
    } catch {
      setError(idea.mode === "generated" && !idea.receipt
        ? "This draft predates company verification. Ask the question again before saving."
        : "We couldn’t save your idea. Try again.");
      setBusy(false);
    }
  }, [configure, idea, mutate, sessionVersion]);

  useEffect(() => {
    if (!resume || !isAuthenticated || isLoading || saved) return;
    const timer = setTimeout(() => {
      if (takeIdeaSave(draft)) void save();
    }, 0);
    return () => clearTimeout(timer);
  }, [draft, isAuthenticated, isLoading, resume, save, saved]);

  async function remove(id: string) {
    setBusy(true);
    setError("");
    try {
      await api.delete(ideasEndpoint + "/" + id);
      void mutate([ideasEndpoint, sessionVersion]);
      router.replace("/research");
    } catch {
      setError("We couldn’t remove this idea. Try again.");
      setBusy(false);
    }
  }

  if (isLoading) return null;
  if (previous) return <PreviousAnswer row={previous} />;
  const next = encodeURIComponent(draftPath(draft) + "&save=1");
  return <div className={styles.actions}>
    {saved ? confirm ? <>
      <span>{saved.tracks?.length ? "Remove this idea and stop checking its figures?" : "Remove this saved idea?"}</span>
      <button disabled={busy} className={styles.link} onClick={() => setConfirm(false)}>Cancel</button>
      <button disabled={busy} className={styles.remove} onClick={() => void remove(saved.id)}>Remove</button>
    </> : <>
      <button className={styles.link} onClick={() => setConfirm(true)}>Remove idea</button>
    </> : isAuthenticated ? <button className={styles.primary} onClick={save} disabled={busy}>
      <Bookmark size={16} /> {busy ? "Saving…" : "Save idea"}
    </button> : <Link prefetch={false} className={styles.primary} href={(REGISTRATION_OPEN ? "/register" : "/login") + "?next=" + next}
      onNavigate={event => {
        if (!requestIdeaSave(draft)) {
          event.preventDefault();
          setError("Allow storage in this tab to keep your idea while you sign in.");
        }
      }}><Bookmark size={16} /> {REGISTRATION_OPEN ? "Create an account to save" : "Sign in to save"}</Link>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Outline({ idea, draft = "", saved }: { idea: ResearchIdea; draft?: string; saved?: SavedIdea }) {
  const [editing, setEditing] = useState(false);
  const { isLoading } = useAuth();
  const configure = useSearchParams().get("configure") === "1";
  const following = Boolean(saved?.tracks?.length);
  const single = idea.companies.length === 1;
  // Keep hook order stable. Missing tickers disable their requests.
  const reports = [
    useIdeaReport(idea, 0, saved?.tracks),
    useIdeaReport(idea, 1, saved?.tracks),
    useIdeaReport(idea, 2, saved?.tracks),
  ];
  const follow = !isLoading && <IdeaFollow idea={idea} reports={reports} draft={draft} saved={saved}
    startOpen={!!saved && configure} />;
  return <>
    <header className={styles.header}>
      <div className={styles.toolbar}>
        <span className={styles.note}>
          {answerLabel[idea.mode]}
          {idea.checked_on && <> · Checked <time dateTime={idea.checked_on}>{dateLabel(idea.checked_on)}</time></>}
        </span>
        {saved ? <span className={styles.saved}><Check size={14} /> Saved {dateLabel(saved.created_at.slice(0, 10))}</span>
          : <SaveAction idea={idea} draft={draft} />}
      </div>
      <h1>{idea.title}</h1>
      <div className={styles.question}>
        <p>{idea.question}</p>
        <button className={styles.link} aria-expanded={editing} onClick={() => setEditing(!editing)}>
          {editing ? "Cancel" : "Refine question"}
        </button>
      </div>
      {editing && <IdeaSearch initial={idea.question} compact
        onUnchanged={idea.checked_on || (idea.mode === "generated" && !idea.receipt) ? undefined : () => setEditing(false)} />}
      {following ? follow : !single && <div className={styles.index}>
        {idea.companies.map(c => <a key={c.ticker} href={"#company-" + c.ticker}>{c.name}</a>)}
      </div>}
      <p className={styles.lead}>{idea.explanation}</p>
      {idea.sources && <ul className={styles.citations} aria-label="Sources for this answer">
        {idea.sources.map(({ title, url }) => <li key={url}>
          <a href={url} target="_blank" rel="noopener noreferrer">
            <span>{new URL(url).hostname.replace(/^www\./, "")}</span>
            <span>{title}</span><ArrowUpRight aria-hidden size={15} />
          </a>
        </li>)}
      </ul>}
      <aside>
        <h2>{idea.mode === "filing" || idea.mode === "market" ? "What this measures" : idea.mode === "web" ? "What to keep in mind" : "What could go wrong?"}</h2>
        <p>{idea.counterpoint}</p>
      </aside>
      {!following && follow}
    </header>
    <section aria-labelledby="businesses">
      <div className={styles.toolbar}>
        <h2 id="businesses">{single ? "Company details" : "Companies to research"}</h2>
        {!reports.some(r => r.mismatch) && <Link prefetch={false} className={styles.link} href={comparisonPath(idea.companies)}
          onNavigate={saved && !single ? () => startSavedComparison(comparisonPath(idea.companies)) : undefined}>
          {single ? "Open company report" : "Compare figures"} <ArrowRight size={16} />
        </Link>}
      </div>
      {idea.checked_on ? <p className={styles.note}>Sales below are company-wide and may cover a different period.</p>
        : single ? <p className={styles.note}>Sales cover the whole company. Check the explanation above against its filings.</p> : <>
        <p className={styles.note}>Figures cover each whole company. They don’t show how much it earns from this idea.</p>
        {idea.mode === "generated" && <p className={styles.note}>Check the connections against the filings. They’re suggestions for research, not verified findings.</p>}
      </>}
      <div className={styles.companies}>
        {idea.companies.map((company, i) => <Business key={company.ticker} company={company} report={reports[i]} single={single}
          track={saved?.tracks?.find(item => item.ticker === company.ticker)} />)}
      </div>
    </section>
    {saved && <SaveAction idea={idea} draft={draft} saved={saved} />}
  </>;
}

function WorkspaceContent({ id, draft }: { id: string; draft: string }) {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const valid = /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(id);
  const { data, error, mutate } = useSWR(valid && isAuthenticated && !isLoading ? [ideasEndpoint, id, sessionVersion] : null,
    () => api.get<SavedIdea>(ideasEndpoint + "/" + id), { shouldRetryOnError: false });
  const local = useSWR(draft && !id ? ["idea-draft", draft, sessionVersion] : null, () => readIdea(draft),
    { revalidateOnFocus: false, dedupingInterval: 0 });
  const loading = <p role="status">Opening research…</p>;
  if (id) {
    if (!valid) return <p role="alert">This link isn’t valid. Open your saved ideas from Research.</p>;
    if (isLoading) return loading;
    if (!isAuthenticated) return <Link className={styles.link} href={"/login?next=" + encodeURIComponent(savedIdeaPath(id))}>
      Sign in to open this saved idea <ArrowRight size={16} />
    </Link>;
    if (error || (data && !validIdea(data.idea))) return <p role="alert">We couldn’t open this idea for your account. <button className={styles.link} onClick={() => void mutate()}>Retry</button></p>;
    return data ? <Outline saved={data} idea={data.idea} /> : loading;
  }
  if (draft && local.isLoading) return loading;
  if (local.data) return <Outline idea={local.data} draft={draft} />;
  return <div className={styles.intro}>
    {draft && <p role="alert">This unsaved idea is no longer available in this tab.</p>}
    <h1>What are you curious about?</h1>
    <p>Ask how a company makes money, what it reported or why a story is in the news.</p>
    <IdeaSearch />
  </div>;
}

export function IdeaWorkspace() {
  const params = useSearchParams();
  const id = params.get("id") ?? "";
  const draft = params.get("draft") ?? "";
  return <div className={styles.page}>
    <nav className={styles.toolbar} aria-label="Research">
      <Link className={styles.link} href="/research"><ArrowLeft size={16} /> Research</Link>
      {(id || draft) && <Link className={styles.link} href={ideaPath}>New idea</Link>}
    </nav>
    <WorkspaceContent key={id + ":" + draft} id={id} draft={draft} />
  </div>;
}

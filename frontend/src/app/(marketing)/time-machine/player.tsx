"use client";

import { useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { ArrowLeft, ArrowRight, ArrowUpRight, Share2 } from "lucide-react";
import { api, fetcher } from "@/lib/api";
import { StressTestSearch } from "@/app/_mkt/stress-test-search";
import type { Round, Listing } from "@/lib/time-machine";
import { challengeInvite, challengePath } from "@/lib/time-machine-challenge";
import { choices, practiceEntry, type Call } from "@/lib/practice-journal";
import { PracticeJournal, SaveCalls } from "./practice-journal";
import { metricValue } from "@/lib/research-intent";
import { FollowStory } from "@/components/stories/story-actions";
import { ArchiveClock } from "@/components/stories/archive-clock";
import { completeWeeklyChallenge, useWeeklyChallenge } from "@/components/stories/use-weekly-challenge";
import styles from "./time-machine.module.css";

const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
const money = (millions: number) => metricValue({ unit: "USD", key: "revenue", value: millions * 1e6 });
const replayPath = (ticker: string, step: Round["step"] | "return", start?: string) => {
  const params = new URLSearchParams({ step });
  if (start) params.set("start", start);
  return `/api/research/companies/${encodeURIComponent(ticker)}/replay?${params}`;
};
const frozen = { revalidateOnFocus: false, revalidateOnReconnect: false, shouldRetryOnError: false };

function Investment({ ticker, start }: { ticker: string; start: string }) {
  const { data, isLoading } = useSWR<{ start: string; end: string; multiple: number } | null>(
    replayPath(ticker, "return", start), fetcher, frozen,
  );
  if (isLoading) return <p role="status" className={styles.fine}>Checking historical share prices…</p>;
  if (!data) return <p className={styles.fine}>Share returns aren’t available for this replay. The figures above describe the business.</p>;
  const value = (1000 * data.multiple).toLocaleString("en-US", { style: "currency", currency: "USD" });
  return <section className={styles.investment}>
    <h2>$1,000 in {ticker} would have become {value}</h2>
    <p>From {day(data.start)} to {day(data.end)}, using the first available closing price after each filing.
      Adjusted for splits and dividends, before fees and taxes. Source: Alpha Vantage.</p>
  </section>;
}

function Accounts({ report, calls }: { report: Round; calls: Call[] }) {
  const columns = report.step === "final"
    ? [...calls.map(c => c.report), report]
    : [{ end: report.priorEnd, figures: report.prior }, report];
  const growth = 100 * (report.figures[0] / columns[0].figures[0] - 1);
  return <figure className={styles.accounts}>
    <figcaption>Annual results <span>US dollars</span></figcaption>
    <table>
      <thead><tr><th scope="col">Year ended</th>{columns.map(c =>
        <th key={c.end} scope="col">{new Date(c.end).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" })}</th>)}</tr></thead>
      <tbody>{[report.revenueLabel ?? "Sales", "Net profit", "Operating cash flow"].map((name, i) =>
        <tr key={name}><th scope="row">{name}</th>{columns.map(c =>
          <td key={c.end} data-loss={c.figures[i] < 0}>{money(c.figures[i])}</td>)}</tr>)}</tbody>
    </table>
    {!report.revenueLabel && <p>Sales {growth < 0 ? "fell" : "grew"} <strong>{Math.abs(growth).toFixed(1)}%</strong> {report.step === "final" ? "over three years" : "in a year"}.</p>}
    <details><summary>Profit vs. cash flow</summary>
      <p>Net profit is what’s left after expenses and tax. Operating cash flow is the cash the business actually brought in or spent running day to day. They can differ because bills and payments don’t always fall in the same year.</p>
    </details>
  </figure>;
}

function CallLog({ calls }: { calls: Call[] }) {
  return <div className={styles.log}>{calls.map(({ choice, note, report }) =>
    <div key={report.id + report.step}><span>{day(report.filed)} · Your call</span>
      <strong>{choice}</strong>{note && <p>“{note}”</p>}
    </div>)}</div>;
}

function Challenge({ opening }: { opening: Round }) {
  const [status, setStatus] = useState("");
  const [manual, setManual] = useState("");
  async function share() {
    setStatus("");
    setManual("");
    const { path, title, text } = challengeInvite(opening);
    const url = new URL(path, window.location.origin).href;
    if (navigator.share) {
      try {
        await navigator.share({ title, text, url });
        return;
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return;
      }
    }
    try {
      await navigator.clipboard.writeText(url);
      setStatus("Challenge link copied.");
    } catch {
      setManual(url);
      setStatus("Select the link below to copy it.");
    }
  }
  return <section className={styles.challenge}>
    <h2>Would a friend make the same call?</h2>
    <p>They’ll start with the same clues. The company name, your choices and your notes stay out of the invite.</p>
    <button type="button" className={styles.primary} onClick={share}><Share2 size={17} aria-hidden /> Challenge a friend</button>
    <div className={styles.status} role="status">{status}</div>
    {manual && <input aria-label="Challenge link" readOnly value={manual} onFocus={e => e.currentTarget.select()} />}
  </section>;
}

export function Player({ count, initialTicker, initialCase }: { count: number; initialTicker?: string; initialCase?: Round }) {
  const weekly = useWeeklyChallenge();
  const [ticker, setTicker] = useState(initialTicker);
  const [current, setCurrent] = useState<Round | undefined>(initialCase);
  const opening = useSWR<Round>(ticker && !current ? replayPath(ticker, "opening") : null, fetcher, frozen);
  const report = current ?? opening.data;
  const [calls, setCalls] = useState<Call[]>([]);
  const [seen, setSeen] = useState<string[]>([]);
  const played = new Set(seen);
  if (weekly?.done) played.add(weekly.id);
  const playedAll = played.size === count;
  const [list, setList] = useState<Listing[]>();
  const [submitting, setSubmitting] = useState(false);
  const busy = submitting || opening.isLoading;
  const [error, setError] = useState("");
  const [choice, setChoice] = useState<Call["choice"] | "">("");
  const [note, setNote] = useState("");
  const top = useRef<HTMLElement>(null);
  const moved = useRef(false);
  useLayoutEffect(() => {
    if (!moved.current) return;
    top.current?.focus({ preventScroll: true });
    top.current?.scrollIntoView({ block: "start", behavior: "instant" });
  }, [report]);

  function resetInput() {
    moved.current = true;
    setChoice("");
    setNote("");
    setError("");
  }

  async function deal(step: "list" | Round["step"], featured?: string, startDate?: string) {
    const replay = ticker && (startDate || step === "next" || step === "final");
    const mystery = step === "opening" ? !featured : report?.step !== "final" && !report?.identity;
    const params = new URLSearchParams({ step, mode: mystery ? "mystery" : "named" });
    if (step === "opening" && mystery) {
      if (!playedAll) played.forEach(id => params.append("skip", id));
      else if (report) params.append("skip", report.id);
    } else if (step !== "list") params.set("case", featured ?? report!.id);
    setSubmitting(true);
    setError("");
    try {
      let next: Round;
      if (replay && step !== "list") {
        next = await api.get<Round>(replayPath(ticker, step, startDate ?? report!.id));
      } else {
        const response = await fetch("/time-machine/deal?" + params);
        if (!response.ok) throw new Error();
        if (step === "list") {
          setList(await response.json());
          return;
        }
        next = await response.json();
        setTicker(undefined);
        if (step === "opening") window.history.replaceState(null, "", mystery ? challengePath(next.id) : "/time-machine");
        if (step === "final" && !seen.includes(next.id)) setSeen([...seen, next.id]);
        if (step === "final" && mystery) completeWeeklyChallenge(next.id);
        if (step === "opening" && playedAll) setSeen([]);
      }
      if (step === "opening") setCalls([]);
      else if (choice && report) setCalls([...calls, { choice, note: note.trim(), report }]);
      setCurrent(next);
      setList(undefined);
      resetInput();
    } catch {
      setError("Couldn’t load that report. Try again.");
    } finally {
      setSubmitting(false);
    }
  }

  const isFinal = report?.step === "final";
  const firstReport = calls[0]?.report ?? report;
  const isWeekly = !ticker && firstReport && firstReport.step !== "final" &&
    !firstReport.identity && weekly?.id === firstReport.id;
  const notice = <div role="status" className={styles.status}>{error || (busy ? "Opening the archive…" : opening.error?.message)}</div>;
  const start = <button disabled={busy} onClick={() => deal("opening")}>
    {playedAll ? "Play again" : played.size ? "Another mystery" : "Play a mystery company"} <ArrowRight size={18} />
  </button>;

  return <main className={styles.page} tabIndex={-1} ref={top} aria-label="Time Machine">
    {!report ? <>
      <header className={styles.cover}>
        <div>
          <p className={styles.kicker}>The penKeep archive</p>
          <h1>Time Machine</h1>
          <p>Pick a company. Go back to an old annual report and decide if you’d have invested. Then see what happened over the next three years.</p>
          <div className={styles.lookup}>
            <StressTestSearch showExamples={false} disabled={busy} onSelect={symbol => {
              resetInput();
              setList(undefined);
              if (symbol === ticker) void opening.mutate();
              else setTicker(symbol);
            }} />
          </div>
          {notice}
          <div className={styles.actions}>
            {weekly && !weekly.done && !seen.length && !busy
              ? <Link href={challengePath(weekly.id)}>Play this week’s mystery <ArrowRight size={18} /></Link>
              : start}
            <button disabled={busy} aria-expanded={!!list} onClick={() => list ? setList(undefined) : deal("list")}>
              {list ? "Hide examples" : "See examples"}
            </button>
          </div>
          {weekly?.done && <p className={styles.fine}>You played this week’s mystery. The next one opens on {weekly.nextDate}.</p>}
        </div>
        <ArchiveClock />
      </header>
      {list ? <section className={styles.list} aria-label="Choose a company">
        {list.map(item => <button key={item.ticker} disabled={busy} onClick={() => deal("opening", item.ticker)}>
          <span>{item.year}</span>{item.company}<ArrowRight size={20} />
        </button>)}
      </section> : <p className={styles.fine}>For companies with comparable US annual filings. No account needed. Notes disappear when you leave unless you save them in this browser.</p>}
      <PracticeJournal />
    </> : <>
      <div className={styles.bar}>
        <button disabled={busy} onClick={() => {
          window.history.replaceState(null, "", "/time-machine");
          setTicker(undefined); setCurrent(undefined); setCalls([]); resetInput();
        }}><ArrowLeft size={16} /> All cases</button>
        <ol aria-label="Timeline">{["Start", "Year 1", "Year 3"].map((label, i) =>
          <li key={label} aria-current={calls.length === i ? "step" : undefined}>{label}</li>)}</ol>
      </div>
      {report.step === "opening" && report.starts && report.starts.length > 1 &&
        <label className={styles.year}>Starting report
          <select value={report.id} disabled={busy} onChange={e => deal("opening", undefined, e.target.value)}>
            {report.starts.map(date => <option key={date} value={date}>{day(date)}</option>)}
          </select>
        </label>}
      <article className={styles.spread}>
        <div>
          <p className={styles.kicker}>{isFinal ? report.ticker : report.identity?.company ?? (isWeekly ? "This week’s mystery" : "Mystery company")} · {day(report.filed)}</p>
          {isFinal ? <>
            <h1>{report.company}</h1>
            <h2>{report.title}</h2>
          </> : <h1>{report.title}</h1>}
          <p>{report.text}</p>
          {!isFinal && report.source && <a href={report.source.url} target="_blank" rel="noreferrer">Annual filing <ArrowUpRight size={15} /></a>}
        </div>
        <Accounts report={report} calls={calls} />
      </article>
      {calls.length > 0 && <CallLog calls={calls} />}
      {isFinal ? <>
        <SaveCalls entry={practiceEntry(calls, report)} />
        <div className={styles.sources}>
          <span>Annual filings</span>
          {report.sources.map(source => <a key={source.filed} href={source.url} target="_blank" rel="noreferrer">{day(source.filed)} <ArrowUpRight size={14} /></a>)}
        </div>
        <Investment ticker={report.ticker} start={calls[0].report.filed} />
        <div className={styles.finish}>
          <FollowStory story={report} />
          <div>
            {!ticker ? <Challenge key={report.id} opening={calls[0].report} /> : <h2>Try a mystery company</h2>}
            {isWeekly && weekly && <p className={styles.fine}>Next weekly mystery: {weekly.nextDate}.</p>}
            {playedAll && <p className={styles.fine}>You’ve played every case.</p>}
            {start}{notice}
          </div>
        </div>
      </> : <form className={styles.call} onSubmit={e => {
        e.preventDefault();
        if (!busy && choice) void deal(report.step === "opening" ? "next" : "final");
      }}>
        <fieldset disabled={busy}>
          <legend>{calls.length ? "What’s your call now?" : "What would you do?"}</legend>
          <div>{choices.map(answer => <label key={answer}>
            <input type="radio" required name="call" value={answer} checked={choice === answer} onChange={() => setChoice(answer)} />
            {answer}
          </label>)}</div>
        </fieldset>
        <div>
          <label htmlFor="reason">Why? <span>Optional</span></label>
          <textarea id="reason" rows={2} value={note} disabled={busy} maxLength={400} onChange={e => setNote(e.target.value)} placeholder="What stood out to you?" />
          <button type="submit" className={styles.primary} disabled={!choice || busy}>
            {calls.length ? "Reveal the outcome" : "See the next year"} <ArrowRight size={18} />
          </button>
          {notice}
        </div>
      </form>}
      {!isFinal && <p className={styles.fine}>Based on the annual report filed on {day(report.filed)}. {report.identity ? "" : "The name and sources appear after your second call."}</p>}
    </>}
  </main>;
}

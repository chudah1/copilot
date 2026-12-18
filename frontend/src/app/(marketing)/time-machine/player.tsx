"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, ArrowUpRight } from "lucide-react";
import type { Round, Listing } from "@/lib/time-machine";
import { metricValue } from "@/lib/research-intent";
import { FollowStory } from "@/components/stories/story-actions";
import { ArchiveClock } from "@/components/stories/archive-clock";
import styles from "./time-machine.module.css";

const choices = ["Invest", "Keep watching", "Pass"];
type Call = { choice: string; note: string; report: Round };
const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
const money = (millions: number) => metricValue({ unit: "USD", key: "revenue", value: millions * 1e6 });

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
      <tbody>{["Sales", "Net profit", "Operating cash flow"].map((name, i) =>
        <tr key={name}><th scope="row">{name}</th>{columns.map(c =>
          <td key={c.end} data-loss={c.figures[i] < 0}>{money(c.figures[i])}</td>)}</tr>)}</tbody>
    </table>
    <p>Sales {growth < 0 ? "fell" : "grew"} <strong>{Math.abs(growth).toFixed(1)}%</strong> {report.step === "final" ? "over three years" : "in a year"}.</p>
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

export function Player({ count }: { count: number }) {
  const [report, setReport] = useState<Round>();
  const [calls, setCalls] = useState<Call[]>([]);
  const [seen, setSeen] = useState<string[]>([]);
  const [list, setList] = useState<Listing[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [choice, setChoice] = useState("");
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

  async function deal(step: "list" | Round["step"], ticker?: string) {
    const mystery = step === "opening" ? !ticker : report?.step !== "final" && !report?.identity;
    const params = new URLSearchParams({ step, mode: mystery ? "mystery" : "named" });
    if (step === "opening" && mystery) {
      if (seen.length < count) seen.forEach(id => params.append("skip", id));
    } else if (step !== "list") params.set("case", ticker ?? report!.id);
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/time-machine/deal?" + params);
      if (!response.ok) throw new Error();
      if (step === "list") {
        setList(await response.json());
        return;
      }
      const next: Round = await response.json();
      setCalls(step === "opening" ? [] : [...calls, { choice, note: note.trim(), report: report! }]);
      if (step === "final" && !seen.includes(next.id)) setSeen([...seen, next.id]);
      if (step === "opening" && seen.length === count) setSeen([]);
      setReport(next);
      setList(undefined);
      resetInput();
    } catch {
      setError("Couldn’t load that report. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const isFinal = report?.step === "final";
  const notice = <div role="status" className={styles.status}>{error || (busy ? "Opening the archive…" : "")}</div>;
  const start = <button className={styles.primary} disabled={busy} onClick={() => deal("opening")}>
    {seen.length === count ? "Play again" : seen.length ? "Another mystery" : "Play a mystery company"} <ArrowRight size={18} />
  </button>;

  return <main className={styles.page} tabIndex={-1} ref={top} aria-label="Time Machine">
    {!report ? <>
      <header className={styles.cover}>
        <div>
          <p className={styles.kicker}>The penKeep archive · {count} cases</p>
          <h1>Time Machine</h1>
          <p>Would you have invested without knowing the name? Read the figures, make your call and see what happened over the next three years.</p>
          <div className={styles.actions}>
            {start}
            <button disabled={busy} aria-expanded={!!list} onClick={() => list ? setList(undefined) : deal("list")}>
              {list ? "Hide names" : "Pick a company"}
            </button>
          </div>
          {notice}
        </div>
        <ArchiveClock />
      </header>
      {list ? <section className={styles.list} aria-label="Choose a company">
        {list.map(item => <button key={item.ticker} disabled={busy} onClick={() => deal("opening", item.ticker)}>
          <span>{item.year}</span>{item.company}<ArrowRight size={20} />
        </button>)}
      </section> : <p className={styles.fine}>Two decisions, about two minutes. No account needed. Your notes stay on this page.</p>}
    </> : <>
      <div className={styles.bar}>
        <button disabled={busy} onClick={() => { setReport(undefined); setCalls([]); resetInput(); }}><ArrowLeft size={16} /> All cases</button>
        <ol aria-label="Timeline">{["Start", "Year 1", "Year 3"].map((label, i) =>
          <li key={label} aria-current={calls.length === i ? "step" : undefined}>{label}</li>)}</ol>
      </div>
      <article className={styles.spread}>
        <div>
          <p className={styles.kicker}>{isFinal ? report.ticker : report.identity?.company ?? "Mystery company"} · {day(report.filed)}</p>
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
        <div className={styles.sources}>
          <span>Annual filings</span>
          {report.sources.map(source => <a key={source.filed} href={source.url} target="_blank" rel="noreferrer">{day(source.filed)} <ArrowUpRight size={14} /></a>)}
        </div>
        <p className={styles.fine}>These are business results. They don’t tell you what you’d have earned on the shares.</p>
        <div className={styles.finish}>
          <FollowStory story={report} />
          <div><h2>{seen.length === count ? "You’ve played every case." : "One more?"}</h2>{start}{notice}</div>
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

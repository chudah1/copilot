"use client";

import { useMemo, useState, useSyncExternalStore } from "react";
import { ArrowUpRight, Bookmark, Check } from "lucide-react";
import { caseKey, learningPrompt, readJournal, type PracticeEntry } from "@/lib/practice-journal";
import { metricValue } from "@/lib/research-intent";
import styles from "./time-machine.module.css";

const key = "penkeep:practice:v1";

function subscribe(refresh: () => void) {
  window.addEventListener("storage", refresh);
  window.addEventListener(key, refresh);
  return () => {
    window.removeEventListener("storage", refresh);
    window.removeEventListener(key, refresh);
  };
}

function snapshot() {
  try { return localStorage.getItem(key); } catch { return null; }
}

function useJournal() {
  const raw = useSyncExternalStore(subscribe, snapshot, () => null);
  const entries = useMemo(() => readJournal(raw), [raw]);
  const [error, setError] = useState("");
  function update(entry: PracticeEntry, action: "save" | "remove") {
    try {
      const latest = readJournal(localStorage.getItem(key));
      const others = latest.filter(item => caseKey(item) !== caseKey(entry));
      // A replay must never overwrite someone's first attempt.
      if (action === "save" && latest.length === others.length) {
        localStorage.setItem(key, JSON.stringify([entry, ...latest]));
      } else if (action === "remove") {
        if (others.length) localStorage.setItem(key, JSON.stringify(others));
        else localStorage.removeItem(key);
      }
      setError("");
      window.dispatchEvent(new Event(key));
    } catch {
      setError("Couldn’t " + action + " this case. Check your browser’s storage settings.");
    }
  }
  return { entries, update, error };
}

export function SaveCalls({ entry }: { entry: PracticeEntry }) {
  const { entries, update, error } = useJournal();
  const saved = entries.find(item => caseKey(item) === caseKey(entry));
  return <section className={styles.reflection} aria-label="Look back at your calls">
    <p>{learningPrompt(entry)}</p>
    <div role="status">
      {saved ? <span><Check size={16} aria-hidden /> {JSON.stringify(saved.calls) === JSON.stringify(entry.calls)
        ? "Saved in All cases on this browser." : "Your original calls are in All cases. This replay wasn’t saved."}</span> : <>
        <button type="button" onClick={() => update(entry, "save")}><Bookmark size={16} aria-hidden /> Save my calls and notes</button>
        <span>{error || "Only on this browser. Anyone using it can see them."}</span>
      </>}
    </div>
  </section>;
}

const dollars = (v: number) => metricValue({ unit: "USD", key: "revenue", value: v * 1e6 });

export function PracticeJournal() {
  const { entries, update, error } = useJournal();
  if (!entries.length) return null;
  const changes = entries.filter(e => e.calls[0].choice !== e.calls[1].choice).length;
  return <section className={styles.journal} aria-label="Saved practice cases">
    <h2>Your saved cases</h2>
    <p className={styles.fine}>On this browser only.{entries.length >= 3 &&
      ` You changed your mind after the second report in ${changes} of ${entries.length} cases.`}</p>
    {entries.map(entry => <details key={caseKey(entry)}>
      <summary><strong>{entry.company}</strong>
        <span>{entry.reports[0].filed.slice(0, 4)}–{entry.reports[2].filed.slice(0, 4)}</span>
      </summary>
      <div className={styles.log}>{entry.reports.map((report, i) =>
        <div key={report.filed}>
          <a href={report.url} target="_blank" rel="noreferrer">{report.filed.slice(0, 4)} filing <ArrowUpRight size={15} aria-hidden /></a>
          <strong>{entry.calls[i]?.choice ?? "Three years later"}</strong>
          <p>{entry.revenueLabel}: {dollars(report.sales)}<br />Net profit: {dollars(report.profit)}<br />Operating cash flow: {dollars(report.cash)}</p>
          {entry.calls[i]?.note && <p>“{entry.calls[i].note}”</p>}
        </div>)}</div>
      <p>{learningPrompt(entry)}</p>
      <button type="button" onClick={() => {
        if (window.confirm("Remove this case and its notes from this browser?")) update(entry, "remove");
      }}>Remove saved case</button>
    </details>)}
    {error && <p role="alert">{error}</p>}
  </section>;
}

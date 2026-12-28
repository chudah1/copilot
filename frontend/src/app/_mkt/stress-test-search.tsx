"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, LoaderCircle, Search, X } from "lucide-react";
import { api } from "@/lib/api";
import { directSymbol, instantCompany, isResearchQuestion, rankMatches, searchExamples, type TickerResult } from "@/lib/ticker-matches";
import { useResearchField, useResearchQuestion } from "@/components/research/idea-search";
import { startResearch } from "@/lib/research-timing";
import { prepareReport } from "@/lib/report-request";
import { recordVisit } from "@/lib/activation";
import styles from "./home.module.css";

export function SearchExamples() {
  return <div className={styles.examples}><span>Try</span>
    {searchExamples.map(({ ticker, name }) => <Link key={ticker} href={`/research/${ticker}`} onNavigate={() => void prepareReport(ticker)}>{name}</Link>)}
  </div>;
}

export function StressTestSearch({ showExamples = true, onSelect, disabled }: {
  showExamples?: boolean;
  onSelect?: (ticker: string) => void;
  disabled?: boolean;
} = {}) {
  const router = useRouter();
  const { field, attach, ready, value: query, setText: setQuery } = useResearchField<HTMLInputElement>();
  const request = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const submitPending = useRef(false);
  const [matches, setMatches] = useState<TickerResult[]>([]);
  const [status, setStatus] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [index, setIndex] = useState(-1);
  const [open, setOpen] = useState(false);
  const { explore, working, error, clearError } = useResearchQuestion();
  const asking = !onSelect && isResearchQuestion(query);
  const show = open && Boolean(query.trim());
  const direct = !onSelect && !matches.length && (status === "done" || status === "error") ? directSymbol(query) : null;

  useEffect(() => () => { clearTimeout(timer.current); request.current++; }, []);

  function close() {
    setOpen(false);
    setIndex(-1);
    clearTimeout(timer.current);
    request.current++;
  }

  function go(ticker: string) {
    close();
    if (onSelect) {
      setQuery(ticker);
      onSelect(ticker);
      return;
    }
    void prepareReport(ticker);
    router.push(`/research/${encodeURIComponent(ticker)}`);
  }

  function lookup(value: string, submit = false) {
    const term = value.trim();
    const version = ++request.current;
    submitPending.current = submit;
    clearTimeout(timer.current);
    setIndex(-1);
    setMatches([]);
    clearError();
    if (!onSelect && isResearchQuestion(term)) {
      setOpen(false);
      setStatus("idle");
      return;
    }
    setOpen(Boolean(term));
    setStatus(term ? "loading" : "idle");
    if (!term) return;
    if (!onSelect) {
      startResearch();
      recordVisit("research_started");
    }
    const instant = instantCompany(term);
    if (instant) {
      setMatches([{ ...instant, exchange: "" }]);
      setStatus("done");
      return;
    }
    timer.current = setTimeout(async () => {
      timer.current = undefined;
      try {
        const results = await api.get<TickerResult[]>(`/api/portfolio/search?q=${encodeURIComponent(term)}`);
        if (version !== request.current) return;
        const ranked = rankMatches(term, results);
        if (submitPending.current && ranked.length) return go(ranked[0].ticker);
        setMatches(ranked);
        setStatus("done");
      } catch {
        if (version === request.current) setStatus("error");
      }
    }, submit ? 0 : 220);
  }

  function submitSearch() {
    const term = query.trim().toUpperCase();
    const example = instantCompany(term);
    if (!term) field.current?.focus();
    else if (asking) void explore(query);
    else if (matches[index]) go(matches[index].ticker);
    else if (example) go(example.ticker);
    else if (matches.length) go(matches[0].ticker);
    else if (show && status === "loading" && !timer.current) submitPending.current = true;
    else lookup(query, true);
  }

  return <div className={styles.search}>
    <form role="search" aria-label={onSelect ? "Company replay" : "Free company research"} onSubmit={e => { e.preventDefault(); submitSearch(); }}
      onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) close(); }}
      onKeyDown={e => { if (e.key === "Escape") { close(); field.current?.focus(); } }}>
      <Search aria-hidden size={23} strokeWidth={1.6} />
      <input id="company-search" ref={attach} disabled={disabled} readOnly={working} role="combobox" aria-label="Search for a company or ticker"
        aria-expanded={show} aria-controls={show ? "company-matches" : undefined} aria-autocomplete="list"
        aria-activedescendant={show && index >= 0 ? "match-" + index : undefined}
        placeholder="Search a company or ticker" autoComplete="off" autoCapitalize="none" spellCheck={false}
        enterKeyHint="search" value={query} onChange={e => { setQuery(e.target.value); lookup(e.target.value); }}
        onFocus={() => { if (query.trim() && !open) lookup(query); }}
        onKeyDown={e => {
          if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
          e.preventDefault();
          if (!show) { lookup(query); return; }
          if (!matches.length) return;
          const next = e.key === "ArrowDown" ? (index + 1) % matches.length : index <= 0 ? matches.length - 1 : index - 1;
          setIndex(next);
          document.getElementById("match-" + next)?.scrollIntoView({ block: "nearest" });
        }} />
      {query && <button type="button" disabled={disabled || working} className={styles.clear} aria-label="Clear search"
        onClick={() => { field.current?.focus(); setQuery(""); lookup(""); }}><X size={18} /></button>}
      <button type="submit" disabled={!ready || disabled || working} className={styles.submit} aria-label={asking ? "Ask" : "Search"} onMouseDown={e => e.preventDefault()}>
        <span>{asking ? "Ask" : "Search"}</span>{working || (show && status === "loading") ? <LoaderCircle size={18} className="motion-safe:animate-spin" /> : <ArrowRight size={19} />}
      </button>
      {show && <div className={styles.dropdown}>
        <div role="status" className={matches.length ? "sr-only" : styles.message}>
          {status === "loading" ? "Searching…" : status === "error" ? "Search is unavailable. Please try again." :
            matches.length ? `${matches.length} ${matches.length === 1 ? "match" : "matches"}` : "No results. Try another name or ticker."}
        </div>
        {direct && <button type="button" className={styles.direct} onMouseDown={e => e.preventDefault()} onClick={() => go(direct)}>
          Open {direct} as a ticker <ArrowRight size={16} />
        </button>}
        <ul id="company-matches" aria-label="Matching companies" role="listbox">
          {matches.map((m, i) => <li key={m.ticker} id={"match-" + i} role="option" aria-selected={index === i}
            onMouseDown={e => e.preventDefault()} onClick={() => go(m.ticker)}>
            <strong>{m.ticker}</strong><span>{m.name}</span><small>{m.exchange}</small>
          </li>)}
        </ul>
      </div>}
    </form>
    {working && <p role="status" className="mt-3 text-sm">Working on your answer…</p>}
    {error && <p role="alert" className="mt-3 text-sm text-destructive">{error}</p>}
    {showExamples && <SearchExamples />}
  </div>;
}

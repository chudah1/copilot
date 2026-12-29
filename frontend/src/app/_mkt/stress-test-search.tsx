"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, LoaderCircle, Search, X } from "lucide-react";
import { searchCompanies } from "@/lib/company-search";
import { directSymbol, searchMode, selectedTicker, searchExamples, type CompanySearchResult } from "@/lib/ticker-matches";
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
  const active = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const submitPending = useRef(false);
  const [result, setResult] = useState<CompanySearchResult | null>(null);
  const [expanded, setExpanded] = useState(false);
  const matches = result?.matches ?? [];
  const [status, setStatus] = useState<"idle" | "loading" | "done" | "choose" | "error" | "invalid">("idle");
  const [index, setIndex] = useState(-1);
  const [open, setOpen] = useState(false);
  const { explore, working, error, clearError } = useResearchQuestion();
  const mode = searchMode(query, !!onSelect);
  const asking = mode === "question";
  const canAsk = mode === "ask-only" || (mode === "directory" && query.trim().length >= 5 && !result?.exact_ticker);
  const canExpand = mode === "directory" && !matches.length && !expanded && status !== "loading";
  const show = open && Boolean(query.trim());
  const direct = !onSelect && !matches.length && (status === "done" || status === "error") ? directSymbol(query) : null;

  useEffect(() => () => { clearTimeout(timer.current); active.current?.abort(); }, []);

  function close() {
    setOpen(false);
    setIndex(-1);
    clearTimeout(timer.current);
    active.current?.abort();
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

  function ask() {
    close();
    void explore(query);
  }

  function lookup(value: string, action: "type" | "submit" | "expand" = "type") {
    const term = value.trim();
    const next = searchMode(term, !!onSelect);
    active.current?.abort();
    submitPending.current = action === "submit";
    clearTimeout(timer.current);
    setIndex(-1);
    setResult(null);
    setExpanded(action === "expand");
    clearError();
    if (next === "question" || next === "empty") {
      setOpen(false);
      setStatus("idle");
      return;
    }
    setOpen(true);
    if (next === "invalid" || next === "ask-only") {
      setStatus("invalid");
      return;
    }
    setStatus("loading");
    if (!onSelect) {
      startResearch();
      recordVisit("research_started");
    }
    timer.current = setTimeout(async () => {
      timer.current = undefined;
      const request = new AbortController();
      active.current = request;
      try {
        const response = await searchCompanies(term, request.signal, next === "directory" && action !== "expand");
        if (request.signal.aborted) return;
        const exact = selectedTicker(response);
        if (submitPending.current && exact) return go(exact);
        setResult(response);
        setStatus(submitPending.current && response.matches.length ? "choose" : "done");
      } catch {
        if (!request.signal.aborted) setStatus("error");
      }
    }, action === "type" ? 220 : 0);
  }

  function submitSearch() {
    const choice = result && selectedTicker(result, index);
    if (!query.trim()) field.current?.focus();
    else if (asking) ask();
    else if (show && choice) go(choice);
    else if (show && matches.length) setStatus("choose");
    else if (show && status === "loading" && !timer.current) submitPending.current = true;
    else if (show && canAsk && (status === "done" || status === "choose")) setStatus("choose");
    else lookup(query, "submit");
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
        <div role="status" className={matches.length && status !== "choose" ? "sr-only" : styles.message}>
          {status === "loading" ? "Searching…" : status === "error" ? "Search is unavailable. Please try again." :
            mode === "ask-only" ? "This is too long for a company name. Ask it as a question instead." :
            status === "invalid" ? (!onSelect && query.trim().length > 500 ? "Shorten your question to 500 characters or fewer." : "Enter a company name or ticker.") :
            status === "choose" ? (matches.length ? "Choose a listing to continue." : "No matching company. Did you mean to ask a question?") :
            canExpand ? "No company found in the SEC directory." :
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
        {canAsk && <button type="button" className={styles.direct} onMouseDown={e => e.preventDefault()} onClick={ask}>
          Ask as a question <ArrowRight size={16} />
        </button>}
        {canExpand && <button type="button" className={styles.direct} title="Search Yahoo Finance for this company"
          onMouseDown={e => e.preventDefault()} onClick={() => { field.current?.focus(); lookup(query, "expand"); }}>
          Search more listings <ArrowRight size={16} />
        </button>}
      </div>}
    </form>
    {working && <p role="status" className="mt-3 text-sm">Working on your answer…</p>}
    {error && <p role="alert" className="mt-3 text-sm text-destructive">{error}</p>}
    {showExamples && <SearchExamples />}
  </div>;
}

"use client";

import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { X } from "lucide-react";
import useSWR, { type SWRResponse } from "swr";
import { fetcher } from "@/lib/api";
import { TickerSearch } from "@/components/portfolio/ticker-search";
import { manualMultiples, researchValuationPath, type ResearchValuation } from "@/lib/research-valuation";
import { comparisonNotes, comparisonPeers, comparisonStarter, comparisonValue, measures, type Measure } from "@/lib/company-comparison";
import { metricValue } from "@/lib/research-intent";
import { takeSavedComparison } from "@/lib/saved-comparison";
import { dateLabel } from "./annual-trends";
import styles from "./comparison.module.css";

export function MarketCapInput({ ticker, value, onChange }: { ticker: string; value: string; onChange: (value: string) => void }) {
  return <label className="block text-xs text-muted-foreground">
    {ticker} market value ($bn)
    <input type="number" min="0" step="any" placeholder="e.g. 125" value={value} onChange={event => onChange(event.target.value)} className="mt-1 block w-full min-w-0 border border-border bg-background px-2.5 py-2 text-sm text-foreground tabular-nums" />
  </label>;
}

function usePeer(symbol: string | undefined, cutoff: string) {
  return useSWR<ResearchValuation>(symbol ? researchValuationPath(symbol, cutoff) : null, fetcher,
    { shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 60_000 });
}

function Profile({ symbol }: { symbol: string }) {
  const { data } = useSWR<{ description?: string; industry?: string } | null>(
    "/api/research/companies/" + encodeURIComponent(symbol) + "/profile", fetcher,
    { shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 60_000 });
  if (!data?.description) return data?.industry ? <p>{data.industry}</p> : null;
  return <details><summary>{data.industry || "About the business"}</summary>
    <p>{data.description} · Yahoo Finance</p></details>;
}

const dollars = (value: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);
const ratio = (value?: number | null) => value == null ? "—" : value.toFixed(1) + "×";

export function CompareCompanies({ ticker, cutoff, primary, caps, setCap }: {
  ticker: string; cutoff: string; primary: SWRResponse<ResearchValuation>;
  caps: Record<string, string>; setCap: (symbol: string, value: string) => void;
}) {
  const params = useSearchParams();
  const peers = comparisonPeers(ticker, params.get("compare"));
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const current = measures.find(m => m.key === params.get("measure")) ?? measures.find(m => m.key === "net_income")!;
  const measure = current.key;
  const results = [primary, usePeer(peers[0], cutoff), usePeer(peers[1], cutoff)];
  const saved = useRef<ReturnType<typeof takeSavedComparison> | null>(null);
  useEffect(() => {
    // Claim the navigation after mount, never during prefetch or render.
    saved.current ??= takeSavedComparison();
    saved.current([ticker, ...peers], measure, results.slice(0, peers.length + 1).map(
      row => cutoff || row.error ? null : row.isValidating ? undefined : row.data,
    ));
  });
  const rows = results.flatMap(({ data, error }) => !error && data?.status === "available" && data.period_end ? [data] : []);
  const notes = comparisonNotes(rows, measure);
  const starter = !cutoff && comparisonStarter(ticker);
  function update(next: string[]) {
    const url = new URL(window.location.href);
    if (next.length) url.searchParams.set("compare", next.join(","));
    else url.searchParams.delete("compare");
    window.history.replaceState(null, "", url);
    setQuery("");
    setError("");
  }
  function add(symbol: string) {
    const next = comparisonPeers(ticker, [...peers, symbol].join(","));
    if (next.length === peers.length) {
      setError("Choose a different company. This one is already in the comparison.");
      return;
    }
    update(next);
  }
  return <section className={styles.compare} aria-label="Compare companies">
    <div className={styles.top}>
      <div><h2>Compare companies</h2>
        <p>Last 12 months · US dollars{rows[0] && " · As of " + dateLabel(rows[0].as_of)}</p>
      </div>
      {peers.length < 2 && <div>
        <TickerSearch research value={query} onChange={text => { setQuery(text); setError(""); }} onSelect={add} placeholder="Add a company or ticker" />
        {error && <p role="alert">{error}</p>}
      </div>}
    </div>
    <div role="group" aria-label="Comparison measure" className={styles.switches}>
      {measures.map(m => <button key={m.key} aria-pressed={m.key === measure}
        onClick={() => {
          const url = new URL(window.location.href);
          url.searchParams.set("measure", m.key);
          window.history.replaceState(null, "", url);
        }}>{m.label}</button>)}
    </div>
    <div aria-live="polite"><h3>{current.question}</h3><p>{current.detail}</p>
      {!!notes.length && <aside>{notes.map(note => <p key={note}>{note}</p>)}</aside>}
      {starter && peers.length === 1 && peers.includes(starter.peer) && <p className={styles.context}>{starter.context}</p>}
    </div>
    <div className={styles.grid} data-count={peers.length + 1}>
      {[ticker, ...peers].map((symbol, i) => {
        const { data, error, mutate } = results[i];
        return <article key={symbol} aria-label={symbol}>
          <header>
            <h4>{i ? <a href={"/research/" + encodeURIComponent(symbol) + (cutoff ? "?as_of=" + cutoff : "")}>{symbol} ↗</a> : symbol}</h4>
            {i > 0 && <button aria-label={"Remove " + symbol} onClick={() => update(peers.filter(p => p !== symbol))}><X size={17} /></button>}
          </header>
          {error ? <p role="alert">Couldn’t load {symbol}. <button onClick={() => void mutate()}>Retry</button></p>
            : !data ? <p role="status">Loading figures…</p>
            : data.status !== "available" || !data.period_end ? <p>No comparable 12-month report for {symbol} on this date.</p>
            : <>
              <p className={styles.name} title={data.company_name}>{data.company_name}</p>
              <Figures data={data} measure={measure} cap={caps[symbol] ?? ""} changeCap={value => setCap(symbol, value)} />
              {!cutoff && <Profile symbol={symbol} />}
            </>}
        </article>;
      })}
      {!peers.length && <div className={styles.empty}>
        <h4>{starter ? ticker + " and " + starter.peer : "Compare with " + ticker}</h4>
        <p>{starter ? starter.context : "Add up to two companies above. Each column uses the latest four quarters available on the research date."}</p>
        {starter && <button onClick={() => add(starter.peer)}>Compare with {starter.peer} →</button>}
      </div>}
    </div>
    <p>A dash means the figure is missing or the ratio doesn’t apply. Market values you enter are estimates.</p>
  </section>;
}

function Figures({ data, measure, cap, changeCap }: {
  data: ResearchValuation; measure: Measure; cap: string; changeCap: (value: string) => void;
}) {
  const value = comparisonValue(data, measure);
  const multiples = cap.trim() ? manualMultiples(data, cap) : data.multiples;
  const rows = [
    ["revenue", data.revenue_label], ["revenue_growth", "Growth"], ["net_income", "Net profit"],
    ["operating_margin", "Operating margin"], ["free_cash_flow", "Free cash flow"],
  ] as const;
  const sources = [...new Map(rows.flatMap(([key]) => data.financial_sources[key] ?? []).map(s => [s.url, s])).values()];
  return <>
    <div className={styles.result}>
      <strong>{value == null ? <span aria-label="Unavailable">—</span> : measure === "revenue_growth" ? value.toFixed(1) + "%" : dollars(value)}</strong>
      <p>{data.period_start ? dateLabel(data.period_start) + " – " : "12 months to "}{dateLabel(data.period_end!)}</p>
    </div>
    <dl>{rows.map(([key, label]) => <div key={key}>
      <dt>{label}</dt><dd>{data[key] == null ? "—" : metricValue({ key, value: data[key],
        unit: key === "operating_margin" || key === "revenue_growth" ? "percent" : "USD" })}</dd>
    </div>)}</dl>
    {!!sources.length && <details><summary>Source filings</summary>
      {sources.map(s => <a key={s.url} href={s.url} target="_blank" rel="noreferrer">Filed {dateLabel(s.filed_at)} ↗</a>)}
    </details>}
    <details><summary>Valuation ratios</summary>
      <MarketCapInput ticker={data.ticker} value={cap} onChange={changeCap} />
      <p>{cap.trim() ? multiples ? "Your estimate" : "Enter a positive market value."
        : multiples && data.quote ? "Closing price on " + dateLabel(data.quote.date) : "Use the value of all shares on " + dateLabel(data.as_of) + ", in billions of US dollars."}</p>
      <dl>{[["P/E", ratio(multiples?.price_earnings)], ["Price / sales", ratio(multiples?.price_sales)],
        ["Price / book", ratio(multiples?.price_book)], ["Price / free cash flow", ratio(multiples?.price_free_cash_flow)]]
        .map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{amount}</dd></div>)}</dl>
      {data.equity_source && <a href={data.equity_source.url} target="_blank" rel="noreferrer">Equity filing ↗</a>}
      {data.shares_source && <a href={data.shares_source.url} target="_blank" rel="noreferrer">Share count filing ↗</a>}
    </details>
  </>;
}

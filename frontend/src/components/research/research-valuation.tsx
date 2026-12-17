"use client";

import { useState } from "react";
import useSWR from "swr";
import { ArrowUpRight, X } from "lucide-react";
import { fetcher } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { InfoTip } from "@/components/ui/info-tip";
import { TickerSearch } from "@/components/portfolio/ticker-search";
import { earningsScenarioValue, manualMultiples, researchValuationPath, type ResearchValuation } from "@/lib/research-valuation";

const compact = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
const dollars = (value: number | null | undefined) => value == null ? "—" : compact.format(value);
const ratio = (value: number | null | undefined) => value == null ? "—" : `${value.toFixed(1)}×`;
const percent = (value: number | null | undefined) => value == null ? "—" : `${value.toFixed(1)}%`;
const formatDay = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T00:00:00Z"));

function SourceLinks({ sources }: { sources?: { url: string; period_end: string; filed_at: string }[] }) {
  const unique = [...new Map((sources ?? []).map(source => [source.url, source])).values()];
  if (!unique.length) return null;
  return <div className="flex flex-wrap gap-2 pt-1">{unique.map((source, index) =>
    <a key={source.url} href={source.url} target="_blank" rel="noreferrer" title={`Filed ${formatDay(source.filed_at)}`} className="text-[10px] text-primary underline underline-offset-2">
      Filing{unique.length > 1 ? ` ${index + 1}` : ""} ↗
    </a>
  )}</div>;
}

function MarketCapInput({ ticker, value, onChange }: { ticker: string; value: string; onChange: (value: string) => void }) {
  return <label className="block text-xs text-muted-foreground">
    {ticker} market value ($bn)
    <input type="number" min="0" step="any" placeholder="e.g. 125" value={value} onChange={event => onChange(event.target.value)} className="mt-1 block w-full min-w-0 border border-border bg-background px-2.5 py-2 text-sm text-foreground tabular-nums" />
  </label>;
}

function ScenarioCalculator({ data }: { data: ResearchValuation }) {
  const [growth, setGrowth] = useState("");
  const [multiple, setMultiple] = useState("");
  const [discount, setDiscount] = useState("");
  const [years, setYears] = useState("5");
  const valid = [growth, multiple, discount, years].every(v => v.trim() !== "");
  const fields = [
    { label: "Annual profit growth (%)", value: growth, setter: setGrowth, min: -99, max: 100, step: "any", explanation: "Your assumption for how much annual net profit changes each year." },
    { label: "Future P/E multiple", value: multiple, setter: setMultiple, min: 0.1, max: 200, step: "any", explanation: "The number of times annual profit you assume investors would pay at the end of the scenario." },
    { label: "Discount rate (%)", value: discount, setter: setDiscount, min: 0, max: 100, step: "any", explanation: "The annual rate you use to translate future equity value into today's money." },
    { label: "Years ahead", value: years, setter: setYears, min: 1, max: 10, step: 1, explanation: "The number of years over which profit changes before the assumed terminal valuation." },
  ];
  const result = valid ? earningsScenarioValue(data.net_income, { growthPct: Number(growth), multiple: Number(multiple), discountPct: Number(discount), years: Number(years) }) : null;
  const lower = result !== null ? earningsScenarioValue(data.net_income, { growthPct: Math.max(-99, Number(growth) - 5), multiple: Math.max(0.1, Number(multiple) - 5), discountPct: Number(discount), years: Number(years) }) : null;
  const upper = result !== null ? earningsScenarioValue(data.net_income, { growthPct: Math.min(100, Number(growth) + 5), multiple: Math.min(200, Number(multiple) + 5), discountPct: Number(discount), years: Number(years) }) : null;
  if (data.net_income == null || data.net_income <= 0) return <div className="border border-border p-4 text-sm text-muted-foreground">The earnings-based calculator needs positive, comparable trailing profit. It does not assign a valuation to loss-making companies.</div>;
  return <section className="space-y-4 border-t border-border/70 pt-5" aria-label="Illustrative valuation calculator">
    <div><h3 className="font-display text-xl italic">Explore a valuation scenario</h3>
      <p className="mt-1 text-sm text-muted-foreground">Starting with reported twelve-month profit of {dollars(data.net_income)}, change the assumptions to see how they affect the implied business equity value.</p>
      <SourceLinks sources={data.financial_sources.net_income} />
    </div>
    <p className="text-xs text-muted-foreground">Set your own assumptions. PenKeep does not estimate future earnings or recommend a multiple.</p>
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">{fields.map(field => <div key={field.label} className="min-w-0">
      <div className="flex items-center gap-1 text-xs text-muted-foreground">{field.label}<InfoTip label={field.label}>{field.explanation}</InfoTip></div>
      <input aria-label={field.label} className="mt-1 block w-full min-w-0 border border-border bg-background px-2.5 py-2 text-sm text-foreground tabular-nums" type="number" value={field.value} min={field.min} max={field.max} step={field.step} onChange={event => field.setter(event.target.value)} />
    </div>)}</div>
    <div className="grid gap-2 sm:grid-cols-3" aria-live="polite">
      {([{ name: "Lower assumptions", value: lower }, { name: "Your assumptions", value: result }, { name: "Higher assumptions", value: upper }] as const).map(scenario => <div key={scenario.name} className="border border-border/70 bg-background/80 p-3">
        <p className="text-xs text-muted-foreground">{scenario.name}</p><p className="mt-1 font-display text-2xl tabular-nums">{dollars(scenario.value)}</p>
      </div>)}
    </div>
    {result === null && <p role="status" className="text-xs text-muted-foreground">Enter your assumptions: growth −99% to 100%, P/E above 0 and up to 200, discount 0–100%, and 1–10 whole years.</p>}
    <p className="text-xs leading-relaxed text-muted-foreground">Lower/higher cases vary growth by 5 percentage points and P/E by 5, within the input bounds. Calculation: projected profit × future P/E, discounted back to the snapshot date. Excludes dividends, dilution and interim cash payments. These are hypothetical equity values, not price targets or expected returns.</p>
  </section>;
}

function ComparisonRow({ ticker, cutoff, onRemove, sharedCap }: { ticker: string; cutoff: string; onRemove?: () => void; sharedCap?: { value: string; setValue: (value: string) => void } }) {
  const { data, isLoading, error } = useSWR<ResearchValuation>(researchValuationPath(ticker, cutoff), fetcher, { shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 60_000 });
  const [localCap, setLocalCap] = useState("");
  const manualCap = sharedCap?.value ?? localCap;
  const setManualCap = sharedCap?.setValue ?? setLocalCap;
  const multiples = data ? (manualCap.trim() ? manualMultiples(data, manualCap) : data.multiples) : null;
  return <tr className="border-b border-border/60 align-top">
    <th scope="row" className="sticky left-0 z-10 min-w-[130px] bg-card py-3 pr-3 text-left">
      <div className="flex items-center gap-2">{onRemove ? <>
        <a href={`/research/${encodeURIComponent(ticker)}${cutoff ? `?as_of=${cutoff}` : ""}`} className="font-semibold text-primary underline underline-offset-2">{ticker}</a>
        <button type="button" aria-label={`Remove ${ticker}`} onClick={onRemove}><X className="size-4 text-muted-foreground" /></button>
      </> : <span className="font-semibold text-primary">{ticker}</span>}</div>
      <p className="mt-1 max-w-36 text-xs font-normal text-muted-foreground">{data?.company_name ?? ""}</p>
      <p className="mt-1 text-[10px] font-normal text-muted-foreground">{error ? "Could not load" : isLoading ? "Loading…" : data?.period_end ? `12m to ${formatDay(data.period_end)}` : "No comparable financials"}</p>
      {data?.status === "available" && <div className="mt-2 font-normal"><MarketCapInput ticker={ticker} value={manualCap} onChange={setManualCap} /></div>}
    </th>
    <td className="min-w-28 px-3 py-3"><p>{dollars(data?.revenue)}</p><p className="text-[10px] text-muted-foreground">{data?.revenue_label}</p><SourceLinks sources={data?.financial_sources.revenue} /></td>
    <td className="px-3 py-3"><p>{percent(data?.revenue_growth)}</p><SourceLinks sources={data?.financial_sources.revenue_growth} /></td>
    <td className="px-3 py-3"><p>{dollars(data?.net_income)}</p><SourceLinks sources={data?.financial_sources.net_income} /></td>
    <td className="px-3 py-3"><p>{percent(data?.operating_margin)}</p><SourceLinks sources={data?.financial_sources.operating_margin} /></td>
    <td className="px-3 py-3"><p>{dollars(data?.free_cash_flow)}</p><SourceLinks sources={data?.financial_sources.free_cash_flow} /></td>
    <td className="px-3 py-3"><p>{ratio(multiples?.price_earnings)}</p><p className="text-[10px] text-muted-foreground">{manualCap.trim() && multiples ? "Your input" : multiples && data?.quote ? `Close ${formatDay(data.quote.date)}` : ""}</p></td>
    <td className="px-3 py-3">{ratio(multiples?.price_sales)}</td>
    <td className="px-3 py-3"><p>{ratio(multiples?.price_book)}</p>{data?.equity_source && <SourceLinks sources={[data.equity_source]} />}</td>
  </tr>;
}

function CompareCompanies({ ticker, cutoff, sharedCap }: { ticker: string; cutoff: string; sharedCap: { value: string; setValue: (value: string) => void } }) {
  const [query, setQuery] = useState("");
  const [peers, setPeers] = useState<string[]>([]);
  return <section className="space-y-3 border-t border-border/70 pt-5" aria-label="Compare companies">
    <div><h3 className="font-display text-xl italic">Compare companies</h3>
      <p className="mt-1 text-sm text-muted-foreground">Choose up to two other companies. Figures use the same research date and the latest comparable twelve-month period for each business.</p></div>
    {peers.length < 2 && <div className="max-w-sm"><TickerSearch value={query} onChange={setQuery} onSelect={symbol => {
      const next = symbol.toUpperCase();
      if (next !== ticker && !peers.includes(next)) setPeers(current => [...current, next].slice(0, 2));
      setQuery("");
    }} placeholder="Search another company" /></div>}
    <div className="overflow-x-auto border border-border/60">
      <table className="w-full min-w-[780px] border-collapse text-left text-xs tabular-nums">
        <thead className="border-b border-border bg-muted/35 text-muted-foreground"><tr>{["Company", "Revenue", "Growth", "Profit", "Operating margin", "Free cash flow", "P/E", "Price/sales", "Price/book"].map((label, index) => <th key={label} scope="col" className={`px-3 py-2 font-medium ${index === 0 ? "sticky left-0 z-10 bg-card" : ""}`}>{label}</th>)}</tr></thead>
        <tbody>{[ticker, ...peers].map(symbol => <ComparisonRow key={`${symbol}:${cutoff}`} ticker={symbol} cutoff={cutoff} sharedCap={symbol === ticker ? sharedCap : undefined} onRemove={symbol === ticker ? undefined : () => setPeers(current => current.filter(item => item !== symbol))} />)}</tbody>
      </table>
    </div>
    <p className="text-xs leading-relaxed text-muted-foreground">Scroll horizontally for valuation ratios. Different companies may report on different fiscal dates. Net revenue for banks and revenue for other companies are different concepts. Use market values in USD from the selected date; entered values are not verified. Missing and non-positive denominators are not assigned a multiple.</p>
  </section>;
}

export function CompanyValuation({ ticker, cutoff }: { ticker: string; cutoff: string }) {
  const { data, error, isLoading, mutate } = useSWR<ResearchValuation>(researchValuationPath(ticker, cutoff), fetcher, { shouldRetryOnError: false, revalidateOnFocus: false, dedupingInterval: 60_000 });
  const [capInput, setCapInput] = useState({ cutoff, value: "" });
  const manualCap = capInput.cutoff === cutoff ? capInput.value : "";
  const setManualCap = (value: string) => setCapInput({ cutoff, value });
  return <section className="space-y-5 border-t border-border/70 p-5 sm:p-6" aria-label="Valuation and comparisons">
    <div><p className="font-mono text-[10px] tracking-[0.18em] uppercase text-primary">Valuation</p><h2 className="mt-2 font-display text-[1.8rem] italic">What does the market value imply?</h2>
      <p className="mt-2 text-sm text-muted-foreground">Compare the value of all the company’s shares with its profit, revenue and cash flow over the last 12 months.</p></div>
    {isLoading && <p role="status" className="text-sm text-muted-foreground">Loading valuation inputs…</p>}
    {error && <div className="border border-border p-3 text-sm">Valuation inputs couldn&apos;t be loaded. <Button className="mt-2" variant="outline" onClick={() => void mutate()}>Try again</Button></div>}
    {data?.status !== "available" && data && <p className="text-sm text-muted-foreground">A comparable twelve-month financial period is unavailable for this date. No valuation has been inferred from annual figures.</p>}
    {data?.status === "available" && <ValuationInputs key={`${ticker}:${cutoff}`} data={data} ticker={ticker} manualCap={manualCap} setManualCap={setManualCap} />}
    <CompareCompanies ticker={ticker} cutoff={cutoff} sharedCap={{ value: manualCap, setValue: setManualCap }} />
  </section>;
}

function ValuationInputs({ data, ticker, manualCap, setManualCap }: { data: ResearchValuation; ticker: string; manualCap: string; setManualCap: (value: string) => void }) {
  const multiples = data ? (manualCap.trim() ? manualMultiples(data, manualCap) : data.multiples) : null;
  return <div className="space-y-4">
      <p className="text-xs text-muted-foreground">Financial period ended {data.period_end && formatDay(data.period_end)} · Research date {formatDay(data.as_of)}</p>
      {data.quote && <p className="text-xs text-muted-foreground">Close: ${data.quote.price.toFixed(2)} on {formatDay(data.quote.date)} · {data.quote.source}{!data.multiples && " · Share basis or filing dates could not be verified."}</p>}
      <div className="grid gap-3 sm:grid-cols-[minmax(0,14rem)_1fr] items-end">
        <MarketCapInput ticker={ticker} value={manualCap} onChange={setManualCap} />
        <p className="text-xs text-muted-foreground">{data.multiples ? "Enter a different market cap to see how the ratios change." : `Enter the market cap on ${formatDay(data.as_of)}, in billions of US dollars. For example, enter 125 for $125 billion, not the price of one share.`}</p>
      </div>
      {manualCap.trim() && !multiples && <p role="alert" className="text-xs text-destructive">Enter a market cap greater than zero.</p>}
      {multiples && <p className="text-xs text-muted-foreground">Market value {dollars(multiples.market_cap)} · {manualCap.trim() ? "Your estimate" : "Estimated from the closing price and the last reported share count"}</p>}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          { label: "P/E", value: multiples?.price_earnings, detail: "Equity market value divided by trailing net income.", sources: data.financial_sources.net_income },
          { label: "Price / sales", value: multiples?.price_sales, detail: "Equity market value divided by trailing reported revenue.", sources: data.financial_sources.revenue },
          { label: "Price / book", value: multiples?.price_book, detail: "Equity market value divided by reported shareholder equity.", sources: data.equity_source ? [data.equity_source] : [] },
          { label: "Price / FCF", value: multiples?.price_free_cash_flow, detail: "Equity market value divided by trailing free cash flow.", sources: data.financial_sources.free_cash_flow },
        ].map(item => <div key={item.label} className="border border-border/60 bg-background/70 p-3"><div className="flex items-center gap-1 text-xs text-muted-foreground">{item.label}<InfoTip label={item.label}>{item.detail}</InfoTip></div><p className="mt-2 text-xl tabular-nums">{ratio(item.value)}</p><SourceLinks sources={item.sources} /></div>)}
      </div>
      {!manualCap.trim() && data.shares_source && <a className="inline-flex items-center gap-1 text-xs text-primary underline" href={data.shares_source.url} target="_blank" rel="noreferrer">Reported share count <ArrowUpRight className="size-3" /></a>}
      <ScenarioCalculator data={data} />
    </div>;
}

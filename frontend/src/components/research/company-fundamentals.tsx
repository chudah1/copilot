"use client";

import { useState } from "react";
import useSWR from "swr";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import { InfoTip } from "@/components/ui/info-tip";
import { Button } from "@/components/ui/button";
import { fetcher } from "@/lib/api";

interface FinancialSource {
  filed_at: string;
  period_end: string;
  url: string;
}

interface FinancialMetric {
  key: string;
  label: string;
  question: string;
  definition: string;
  value: number | null;
  unit: "USD" | "percent" | "ratio";
  sources: FinancialSource[];
}

interface ResearchSnapshot {
  ticker: string;
  company_name: string;
  as_of: string;
  status: "available" | "unavailable" | "unsupported";
  period_start: string | null;
  period_end: string | null;
  filed_at: string | null;
  source_url: string | null;
  currency: "USD";
  metrics: FinancialMetric[];
}

function dateLabel(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T00:00:00Z"));
}

function metricValue(metric: FinancialMetric) {
  if (metric.value === null) return "Not available";
  if (metric.unit === "percent") {
    const sign = metric.key === "revenue_growth" && metric.value > 0 ? "+" : "";
    return `${sign}${metric.value.toFixed(1)}%`;
  }
  if (metric.unit === "ratio") return `${metric.value.toFixed(2)}×`;
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 }).format(metric.value);
}

function metricContext(metric: FinancialMetric) {
  const value = metric.value;
  if (value === null) return "No comparable figure was available in this filing.";
  if (metric.key === "revenue_growth") {
    return value === 0 ? "Sales were unchanged from the previous year." : `Sales ${value > 0 ? "increased" : "decreased"} by ${Math.abs(value).toFixed(1)}% from the previous year.`;
  }
  if (metric.key === "operating_margin") {
    return value < 0 ? `The company lost about ${Math.abs(value).toFixed(1)} cents from operations for each dollar of sales.` : `About ${value.toFixed(1)} cents per dollar of sales remained as operating profit.`;
  }
  if (metric.key === "operating_cash_flow") {
    return value > 0 ? "The business generated cash from its operations." : value < 0 ? "The business used cash in its operations." : "Operations generated no net cash.";
  }
  if (metric.key === "net_income") {
    return value > 0 ? "The company reported a net profit." : value < 0 ? "The company reported a net loss." : "The company reported no net profit or loss.";
  }
  if (metric.key === "current_ratio") {
    return `At year-end, the company had ${value.toFixed(2)} dollars in short-term assets for each dollar of short-term liabilities.`;
  }
  return metric.definition;
}

function MetricCard({ metric }: { metric: FinancialMetric }) {
  return (
    <article className="flex min-w-0 flex-col border border-border/65 bg-background/80 p-4 sm:p-5">
      <p className="text-sm leading-snug text-muted-foreground">{metric.question}</p>
      <p className={`mt-3 leading-none text-foreground ${metric.value === null ? "text-base" : "font-display text-[2rem] tabular-nums sm:text-[2.35rem]"}`}>
        {metricValue(metric)}
      </p>
      <div className="mt-2 flex items-center gap-1.5">
        <p className="font-mono text-[10px] uppercase tracking-[0.13em] text-muted-foreground">{metric.label}</p>
        <InfoTip label={metric.label}>{metric.definition}</InfoTip>
      </div>
      <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{metricContext(metric)}</p>
      {metric.value !== null && metric.sources.length > 0 && (
        <div className="mt-auto flex flex-wrap gap-x-3 gap-y-1 pt-4">
          {metric.sources.map((source) => (
            <a key={source.url + source.period_end} href={source.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary underline underline-offset-2">
              {metric.sources.length > 1 ? dateLabel(source.period_end) : "Source filing"} <ArrowUpRight className="size-3" />
            </a>
          ))}
        </div>
      )}
    </article>
  );
}

export function CompanyFundamentals({ ticker }: { ticker: string }) {
  const [selectedDate, setSelectedDate] = useState("");
  const [appliedDate, setAppliedDate] = useState("");
  const today = new Date().toISOString().slice(0, 10);
  const key = `/api/research/companies/${encodeURIComponent(ticker)}${appliedDate ? `?as_of=${appliedDate}` : ""}`;
  const { data, error, isLoading, mutate } = useSWR<ResearchSnapshot>(key, fetcher, {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
    dedupingInterval: 60_000,
  });
  const historical = Boolean(appliedDate && appliedDate < today);

  return (
    <section className="product-panel overflow-hidden" aria-label="Company financial research">
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-primary">Company fundamentals</p>
            <h2 className="mt-2 font-display text-[1.8rem] italic leading-tight text-foreground sm:text-[2.1rem]">{data?.company_name ?? ticker}</h2>
            <p className="mt-2 max-w-xl text-sm leading-relaxed text-muted-foreground">
              Understand the business through its reported financial results.
            </p>
          </div>
          <form className="space-y-2 sm:min-w-52" onSubmit={(event) => { event.preventDefault(); setAppliedDate(selectedDate); }}>
            <label htmlFor="research-date" className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">
              <CalendarDays className="size-3.5" /> Research as of
              <InfoTip label="Research as of">Choose a past date to see only annual financial statements filed by the end of that day. This is historical information, not a prediction or backtest.</InfoTip>
            </label>
            <div className="flex flex-wrap gap-2">
              <input id="research-date" aria-label="Research date" type="date" max={today} value={selectedDate || today} onChange={(event) => setSelectedDate(event.target.value)} className="min-w-0 flex-1 border border-border bg-background px-2.5 py-2 font-sans text-sm text-foreground" />
              <Button type="submit" variant="outline" disabled={!selectedDate || selectedDate === appliedDate || selectedDate > today}>View</Button>
            </div>
            {appliedDate && <button type="button" onClick={() => { setSelectedDate(""); setAppliedDate(""); }} className="text-xs text-primary underline underline-offset-2">Back to latest filings</button>}
          </form>
        </div>
      </div>

      <div className="space-y-4 p-5 sm:p-6" aria-live="polite">
        {isLoading && <div className="space-y-3" role="status"><p className="text-sm text-muted-foreground">Reading annual financial filings…</p><div className="grid grid-cols-2 gap-3 sm:grid-cols-3">{[1, 2, 3].map((item) => <div key={item} className="h-28 animate-pulse border border-border/60 bg-muted/40" />)}</div></div>}
        {error && <div className="border border-border p-4"><p className="text-sm text-foreground">We couldn&apos;t load the financial filings.</p><p className="mt-1 text-xs text-muted-foreground">The data source may be temporarily unavailable.</p><Button variant="outline" className="mt-3" onClick={() => void mutate()}>Try again</Button></div>}
        {data?.status === "unsupported" && !error && (
          <p className="text-sm leading-relaxed text-muted-foreground">Annual financial research is currently available for companies we can match to US SEC filings. We don&apos;t have coverage for this ticker yet. You can still use the risk check below.</p>
        )}
        {data?.status === "unavailable" && !error && (
          <p className="text-sm leading-relaxed text-muted-foreground">No comparable annual US-dollar financial statements were found for {dateLabel(data.as_of)}. We won&apos;t substitute figures from another date.</p>
        )}
        {data?.status === "available" && !error && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 border border-border/60 bg-muted/30 px-3.5 py-3">
              <p className="text-sm text-foreground">
                {historical ? `Known by ${dateLabel(data.as_of)}` : "Latest annual financials"} · FY ended {data.period_end && dateLabel(data.period_end)}
              </p>
              {data.source_url && data.filed_at && <a href={data.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs text-primary underline underline-offset-2">Filed {dateLabel(data.filed_at)} <ArrowUpRight className="size-3.5" /></a>}
            </div>
            {historical && <p className="text-xs leading-relaxed text-muted-foreground">Only filings published by the selected date are shown. Later results and stock performance are excluded from this snapshot. The company name and ticker identify the company today.</p>}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{data.metrics.map((metric) => <MetricCard key={metric.key} metric={metric} />)}</div>
            <p className="text-xs leading-relaxed text-muted-foreground">Source: SEC annual filings (US GAAP, USD). Annual figures may not reflect newer quarterly results. Missing or incompatible figures are left blank. These facts are for research, not a buy or sell recommendation.</p>
          </>
        )}
      </div>
    </section>
  );
}

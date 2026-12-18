"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import { InfoTip } from "@/components/ui/info-tip";
import { Button } from "@/components/ui/button";
import { fetcher } from "@/lib/api";
import { CompanyValuation } from "@/components/research/research-valuation";
import { Finding } from "@/components/research/research-questions";
import { FollowCompany, useFollowing } from "@/components/research/following";
import { startResearch, recordMilestone } from "@/lib/research-timing";
import { useAuth } from "@/lib/auth";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { metricValue, questionId, readResearch, saveResearch, type FinancialSource, type ResearchPeriod, type ResearchQuestion } from "@/lib/research-intent";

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
  period?: ResearchPeriod;
  metrics: FinancialMetric[];
  history?: Array<{ period_end: string; revenue: number; revenue_label?: string; source: FinancialSource; net_income: number | null; operating_cash_flow: number | null }>;
}

type CompanyProfile = { name: string; industry: string | null; exchange: string | null; fiscal_year_end: string | null; filings_url: string };
const PERIODS: { key: ResearchPeriod; label: string }[] = [
  { key: "quarterly", label: "Quarter" },
  { key: "ttm", label: "Last 12 months" },
  { key: "annual", label: "Financial year" },
];

function dateLabel(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T00:00:00Z"));
}

function metricContext(metric: FinancialMetric, period: ResearchPeriod) {
  const value = metric.value;
  if (value === null) return "No comparable figure was available in this filing.";
  if (metric.key === "revenue_growth") {
    const comparison = period === "quarterly" ? "the same quarter last year" : period === "ttm" ? "the preceding twelve months" : "the previous year";
    const subject = metric.label === "Net revenue growth" ? "Net revenue" : "Sales";
    return value === 0 ? `${subject} was unchanged from ${comparison}.` : `${subject} ${value > 0 ? "increased" : "decreased"} by ${Math.abs(value).toFixed(1)}% from ${comparison}.`;
  }
  if (metric.key === "operating_margin") {
    return value < 0 ? `The company lost about ${Math.abs(value).toFixed(1)} cents from operations for each dollar of sales.` : `About ${value.toFixed(1)} cents per dollar of sales remained as operating profit.`;
  }
  if (metric.key === "operating_cash_flow") {
    if (metric.question.startsWith("How much cash moved")) return metric.definition;
    return value > 0 ? "The business generated cash from its operations." : value < 0 ? "The business used cash in its operations." : "Operations generated no net cash.";
  }
  if (metric.key === "net_income") {
    return value > 0 ? "The company reported a net profit." : value < 0 ? "The company reported a net loss." : "The company reported no net profit or loss.";
  }
  if (metric.key === "current_ratio") {
    return `At period end, the company had ${value.toFixed(2)} dollars in short-term assets for each dollar of short-term liabilities.`;
  }
  return metric.definition;
}

function MetricCard({ metric, period, selected, full, toggle }: {
  metric: FinancialMetric; period: ResearchPeriod; selected: boolean; full: boolean; toggle: () => void;
}) {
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
      <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{metricContext(metric, period)}</p>
      {metric.value !== null && metric.sources.length > 0 && (
        <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-4">
          {metric.sources.map((source) => (
            <a key={source.url + source.period_end} href={source.url} target="_blank" rel="noreferrer" title={`Filed ${dateLabel(source.filed_at)}`} className="inline-flex items-center gap-1 text-xs text-primary underline underline-offset-2">
              {metric.sources.length > 1 ? dateLabel(source.period_end) : "Source filing"} <ArrowUpRight className="size-3" />
            </a>
          ))}
          <div className="mt-2 flex w-full flex-wrap items-center gap-2 border-t border-border/50 pt-2">
            <button type="button" onClick={toggle} aria-pressed={selected} disabled={!selected && full}
              aria-label={`Add question: ${metric.label}`}
              className="py-1 text-xs font-medium text-primary disabled:text-muted-foreground">
              {selected ? "✓ Selected" : full ? "3 selected" : "+ Add question"}
            </button>
            {selected && <a href="#research-questions" className="ml-auto py-1 text-xs text-primary underline underline-offset-2">Review ↓</a>}
          </div>
        </div>
      )}
    </article>
  );
}

export function CompanyFundamentals({ ticker }: { ticker: string }) {
  return <Suspense fallback={<p role="status">Loading financial research…</p>}>
    <DatedFundamentals ticker={ticker} />
  </Suspense>;
}

function applyDate(date: string) {
  const url = new URL(window.location.href);
  if (date) url.searchParams.set("as_of", date);
  else url.searchParams.delete("as_of");
  window.history.replaceState(null, "", url);
}

function DatedFundamentals({ ticker }: { ticker: string }) {
  const appliedDate = useSearchParams().get("as_of") ?? "";
  const today = new Date().toISOString().slice(0, 10);
  if (appliedDate && (!/^\d{4}-\d{2}-\d{2}$/.test(appliedDate) || appliedDate > today ||
    !Number.isFinite(Date.parse(appliedDate)) || new Date(appliedDate).toISOString().slice(0, 10) !== appliedDate)) {
    return <div className="product-panel space-y-3 p-5">
      <p>This research date is invalid or in the future.</p>
      <Button variant="outline" onClick={() => applyDate("")}>View latest filings</Button>
    </div>;
  }
  return <FinancialReport ticker={ticker} appliedDate={appliedDate} today={today} />;
}

function FinancialReport({ ticker, appliedDate, today }: { ticker: string; appliedDate: string; today: string }) {
  const router = useRouter();
  const { isAuthenticated, isLoading: authLoading } = useAuth();
  const [questions, setQuestions] = useState<ResearchQuestion[]>([]);
  const { data: follows } = useFollowing();
  const followed = follows?.some(item => item.ticker === ticker);
  const [storageError, setStorageError] = useState(false);
  function continueWithResearch(auth?: "login" | "register") {
    if (!saveResearch({ ticker, questions })) {
      setStorageError(true);
      return;
    }
    const next = "/connect?" + new URLSearchParams({ source: "research", ticker });
    router.push(auth ? `/${auth}?${new URLSearchParams({ next })}` : next);
  }
  const [period, setPeriod] = useState<ResearchPeriod>("ttm");
  const [selectedDate, setSelectedDate] = useState(appliedDate);
  const editingQuestions = useSearchParams().get("edit_questions") === "1";
  useEffect(() => {
    if (!editingQuestions) return;
    const draft = readResearch(ticker);
    if (!draft) return;
    const restore = window.setTimeout(() => {
      setQuestions(draft.questions);
      setPeriod(draft.questions[0].period);
    }, 0);
    return () => window.clearTimeout(restore);
  }, [editingQuestions, ticker]);
  const key = `/api/research/companies/${encodeURIComponent(ticker)}?period=${period}${appliedDate ? `&as_of=${appliedDate}` : ""}`;
  const { data, error, isLoading, mutate } = useSWR<ResearchSnapshot>(key, fetcher, {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
    dedupingInterval: 60_000,
  });
  const historical = Boolean(appliedDate && appliedDate < today);
  useEffect(() => { startResearch(); }, []);
  useEffect(() => {
    if (data?.status === "available" && !error) recordMilestone("report");
  }, [data, error]);
  const { data: profile } = useSWR<CompanyProfile | null>(
    !historical && data?.status !== "unsupported" ? `/api/research/companies/${encodeURIComponent(ticker)}/profile` : null,
    fetcher,
    { revalidateOnFocus: false, shouldRetryOnError: false, dedupingInterval: 60_000 },
  );
  const reportedPeriod = data?.period ?? period;
  const defaults = data?.status === "available" && !error
    ? ["revenue_growth", "net_income", "operating_cash_flow", "revenue"].flatMap(key => {
      const metric = data.metrics.find(m => m.key === key);
      if (!metric || metric.value === null || !metric.sources.length || !data.period_end) return [];
      return [{ ...metric, value: metric.value, period: reportedPeriod, period_end: data.period_end, as_of: data.as_of }];
    }).slice(0, 3) : [];
  const periodLabel = reportedPeriod === "quarterly" ? "Quarter ended" : reportedPeriod === "ttm" ? "12 months ended" : "FY ended";
  const history = data?.history ?? [];
  const historyScale = Math.max(1, ...history.map((point) => Math.abs(point.revenue)));

  return (
    <section className="product-panel overflow-hidden" aria-label="Company financial research">
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-primary">Company fundamentals</p>
            <h2 className="mt-2 font-display text-[1.8rem] italic leading-tight text-foreground sm:text-[2.1rem]">{data?.company_name ?? ticker}</h2>
            {!historical && profile && <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              {profile.industry && <span>{profile.industry}</span>}
              {profile.exchange && <span>{profile.exchange}</span>}
              <a href={profile.filings_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary underline underline-offset-2">Company filings <ArrowUpRight className="size-3" /></a>
            </div>}
          </div>
          <form className="space-y-2 sm:min-w-52" onSubmit={(event) => { event.preventDefault(); applyDate(selectedDate); }}>
            <label htmlFor="research-date" className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">
              <CalendarDays className="size-3.5" /> Research as of
              <InfoTip label="Research as of">Choose a past date to see only financial statements filed by the end of that day. This is historical information, not a prediction or backtest.</InfoTip>
            </label>
            <div className="flex flex-wrap gap-2">
              <input id="research-date" aria-label="Research date" type="date" max={today} value={selectedDate || today} onChange={(event) => setSelectedDate(event.target.value)} className="min-w-0 flex-1 border border-border bg-background px-2.5 py-2 font-sans text-sm text-foreground" />
              <Button type="submit" variant="outline" disabled={!selectedDate || selectedDate === appliedDate || selectedDate > today}>View</Button>
            </div>
            {appliedDate && <button type="button" onClick={() => { setSelectedDate(""); applyDate(""); }} className="text-xs text-primary underline underline-offset-2">Back to latest filings</button>}
          </form>
        </div>
        {data?.status === "available" && !error && <div className="mt-4 space-y-2">
          <p className="text-xs text-muted-foreground">{periodLabel} {data.period_end && dateLabel(data.period_end)} · As of {dateLabel(data.as_of)}</p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {["revenue", "revenue_growth", "net_income", "operating_cash_flow"].map(key => {
              const metric = data.metrics.find(m => m.key === key);
              return metric && <div key={key} className="border-l-2 border-primary/40 pl-3">
                <p className="text-xs text-muted-foreground">{metric.label}</p>
                <p className="text-lg tabular-nums">{metricValue(metric)}</p>
              </div>;
            })}
          </div>
          <p className="text-sm leading-relaxed">{data.metrics.filter(m => m.value !== null &&
            (m.key === "revenue_growth" || (m.key === "net_income" && m.value < 0) ||
              (m.key === "operating_cash_flow" && m.value < 0 && !m.question.startsWith("How much cash moved"))))
            .map(m => metricContext(m, reportedPeriod)).join(" ")}</p>
        </div>}
        <div id="follow-company" className="mt-4 scroll-mt-28">
          <FollowCompany ticker={ticker} defaults={defaults} historical={historical}
            questions={questions} restoreQuestions={setQuestions} />
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-1.5" aria-label="Financial period">
          {PERIODS.map((option) => <button key={option.key} type="button" aria-pressed={period === option.key} onClick={() => setPeriod(option.key)} className={`border px-3 py-2 text-xs transition-colors ${period === option.key ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background text-muted-foreground hover:text-foreground"}`}>{option.label}</button>)}
          <InfoTip label="Financial period">A quarter covers three months. Last 12 months covers a full year ending at the latest reported quarter. The financial year is the full year in the annual report. Balance sheet values always come from period end.</InfoTip>
        </div>
      </div>

      <div className="space-y-4 p-5 sm:p-6" aria-live="polite">
        {isLoading && <div className="space-y-3" role="status"><p className="text-sm text-muted-foreground">Reading financial filings…</p><div className="grid grid-cols-2 gap-3 sm:grid-cols-3">{[1, 2, 3].map((item) => <div key={item} className="h-28 animate-pulse border border-border/60 bg-muted/40" />)}</div></div>}
        {error && <div className="border border-border p-4"><p className="text-sm text-foreground">We couldn&apos;t load the financial filings.</p><p className="mt-1 text-xs text-muted-foreground">The data source may be temporarily unavailable.</p><Button variant="outline" className="mt-3" onClick={() => void mutate()}>Try again</Button></div>}
        {data?.status === "unsupported" && !error && (
          <p className="text-sm leading-relaxed text-muted-foreground">Financial research is currently available for companies we can match to US SEC filings. We don&apos;t have coverage for this ticker yet. You can still use the risk check below.</p>
        )}
        {data?.status === "unavailable" && !error && (
          <div className="space-y-3"><p className="text-sm leading-relaxed text-muted-foreground">No complete comparable {period === "ttm" ? "four-quarter period" : period === "quarterly" ? "quarter" : "financial year"} was available by {dateLabel(data.as_of)}. We won&apos;t substitute figures from another period.</p>
            {period !== "annual" && <Button variant="outline" onClick={() => setPeriod("annual")}>View financial year instead</Button>}
          </div>
        )}
        {data?.status === "available" && !error && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 border border-border/60 bg-muted/30 px-3.5 py-3">
              <p className="text-sm text-foreground">
                {historical ? `Known by ${dateLabel(data.as_of)}` : "Latest available"} · {periodLabel} {data.period_end && dateLabel(data.period_end)}
              </p>
              {data.source_url && data.filed_at && <a href={data.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs text-primary underline underline-offset-2">Filed {dateLabel(data.filed_at)} <ArrowUpRight className="size-3.5" /></a>}
            </div>
            {historical && <p className="text-xs leading-relaxed text-muted-foreground">Only filings published by the selected date are shown. Later results and stock performance are excluded from this snapshot. The company name and ticker identify the company today.</p>}
            <p className="text-sm text-muted-foreground">Choose up to three figures to follow. You can edit the questions below.</p>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{data.metrics.map(metric => {
              const id = questionId({ key: metric.key, period: reportedPeriod, as_of: data.as_of });
              const selected = questions.some(q => questionId(q) === id);
              return <MetricCard key={metric.key} metric={metric} period={reportedPeriod} selected={selected} full={questions.length >= 3}
                toggle={() => {
                  if (selected) setQuestions(questions.filter(q => questionId(q) !== id));
                  else if (metric.value !== null && data.period_end) {
                    setQuestions([...questions, { ...metric, value: metric.value, period: reportedPeriod, period_end: data.period_end, as_of: data.as_of }]);
                  }
                }} />;
            })}</div>
            <p className="text-xs leading-relaxed text-muted-foreground">Source: SEC annual and quarterly filings (US GAAP, USD). {reportedPeriod === "ttm" ? "The latest four fiscal quarters are combined or reconciled from comparable year-to-date and annual figures. " : ""}Missing or incompatible figures are left blank. These facts are for research, not a buy or sell recommendation.</p>
          </>
        )}
        {questions.length > 0 && <section id="research-questions" className="scroll-mt-24 space-y-4 border border-primary/30 bg-primary/5 p-4 sm:p-5">
          <h3 className="font-display text-2xl italic">Questions to revisit · {questions.length}/3</h3>
          <p className="text-sm text-muted-foreground">Follow these figures before buying, or save them with a position you own.</p>
          {questions.map((item, index) => <div key={questionId(item)} className="space-y-2 border-t border-border/60 pt-3">
            <Finding item={item} />
            <div className="flex items-center gap-3">
              <textarea aria-label={`Question about ${item.label}`} autoFocus={editingQuestions && index === 0} rows={2} maxLength={300} value={item.question}
                onChange={event => setQuestions(questions.map(q => q === item ? { ...q, question: event.target.value } : q))}
                className="min-w-0 flex-1 resize-y border border-border bg-background p-2 text-base sm:text-sm" />
              <button type="button" aria-label={`Remove question ${index + 1}`} className="py-2 text-xs underline" onClick={() => setQuestions(questions.filter(q => q !== item))}>Remove</button>
            </div>
          </div>)}
          <div className="flex flex-wrap items-center gap-4">
            <Button type="submit" form="follow-research" disabled={authLoading || questions.some(q => !q.question.trim())}>
              {followed ? "Replace followed questions" : `Follow ${ticker} with these questions`}
            </Button>
            <Button variant="outline" disabled={authLoading || questions.some(q => !q.question.trim())}
              onClick={() => continueWithResearch(isAuthenticated ? undefined : REGISTRATION_OPEN ? "register" : "login")}>
              I own {ticker}
            </Button>
          </div>
          {storageError && <p role="alert" className="text-sm text-destructive">Allow storage in this tab to keep your questions while you continue.</p>}
        </section>}
        {!error && history.length > 0 && <section className="border-t border-border/70 pt-5" aria-label="Annual financial history">
          <h3 className="font-display text-[1.5rem] italic">Annual financial history</h3>
          <p className="mt-1 text-xs text-muted-foreground">Revenue over time, with profit and operating cash flow where available. All filings were available by the selected date. Reporting definitions can change across years.</p>
          <div className="mt-4 space-y-3">
            {history.map((point) => <div key={point.period_end} className="grid grid-cols-[5rem_minmax(0,1fr)] items-center gap-3">
              <a href={point.source.url} target="_blank" rel="noreferrer" title={`Filed ${dateLabel(point.source.filed_at)}`} className="text-xs text-primary underline underline-offset-2">{dateLabel(point.period_end)}</a>
              <div>
                <div className="flex items-center justify-between gap-2 text-xs"><span>{point.revenue_label ?? "Revenue"}</span><span className="tabular-nums">{new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 }).format(point.revenue)}</span></div>
                <div className="mt-1 h-2 bg-muted/60"><div className="h-2 bg-primary/65" style={{ width: `${Math.abs(point.revenue) / historyScale * 100}%` }} /></div>
                <p className="mt-1.5 text-[11px] text-muted-foreground">Profit {point.net_income === null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 }).format(point.net_income)} · Operating cash {point.operating_cash_flow === null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 }).format(point.operating_cash_flow)}</p>
              </div>
            </div>)}
          </div>
        </section>}
      </div>
      <div id="valuation" className="scroll-mt-24">
        {data?.status !== "unsupported" ? <CompanyValuation key={ticker} ticker={ticker} cutoff={appliedDate} /> : <p className="p-5 text-sm">Valuation isn’t available for this company.</p>}
      </div>
    </section>
  );
}

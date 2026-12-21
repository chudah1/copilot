"use client";

import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ArrowRight, ArrowUpRight, CalendarDays, Search } from "lucide-react";
import Link from "next/link";
import { growthSentence, reportLead, reportPath, type FinancialMetric, type ResearchSnapshot } from "@/lib/research-report";
import { fetchReport } from "@/lib/report-request";
import { AnnualTrends, HistoryTable, dateLabel } from "./annual-trends";
import styles from "./report.module.css";
import { InfoTip } from "@/components/ui/info-tip";
import { Button } from "@/components/ui/button";
import { fetcher } from "@/lib/api";
import { Finding } from "@/components/research/research-questions";
import { FollowCompany, useFollowing } from "@/components/research/following";
import { startResearch, recordMilestone } from "@/lib/research-timing";
import { getChoice, recordVisit, subscribeChoice } from "@/lib/activation";
import { useAuth } from "@/lib/auth";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { metricValue, questionId, readResearch, saveResearch, type ResearchPeriod, type ResearchQuestion } from "@/lib/research-intent";

const RiskCheck = dynamic(() => import("./risk-check"), {
  loading: () => <p role="status">Loading risk check…</p>,
});
const CompanyValuation = dynamic(() => import("./research-valuation").then(m => m.CompanyValuation), {
  loading: () => <p role="status">Loading financial tools…</p>,
});

type CompanyProfile = { name: string; description?: string | null; industry: string | null; exchange: string | null; fiscal_year_end: string | null; filings_url: string };
const PERIODS: { key: ResearchPeriod; label: string }[] = [
  { key: "quarterly", label: "Quarter" },
  { key: "ttm", label: "Last 12 months" },
  { key: "annual", label: "Financial year" },
];


const sections = ["Overview", "Financials", "Compare", "Valuation", "Risks", "History"];

function subscribeSection(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

function useReportSection() {
  const params = useSearchParams();
  const hash = useSyncExternalStore(subscribeSection, () => window.location.hash.slice(1), () => "");
  if (hash === "research-questions") return "financials";
  if (sections.some(section => section.toLowerCase() === hash)) return hash;
  if (params.get("resume") === "1") return "risks";
  if (params.get("edit_questions") === "1") return "financials";
  return "overview";
}

function watchQuestion(metrics: FinancialMetric[]) {
  const value = (key: string) => metrics.find(metric => metric.key === key)?.value;
  const cash = metrics.find(metric => metric.key === "operating_cash_flow");
  const income = value("net_income");
  const growth = value("revenue_growth");
  if (growth != null && growth < 0) return "Why did revenue fall? Look for changes in prices and how much the company sold.";
  if (income != null && income < 0) return "The company reported a loss. Which costs would need to fall for it to turn a profit?";
  if (cash?.question.startsWith("How much cash moved")) return "How much has the bank set aside for loans that customers might not repay?";
  if (cash?.value != null && cash.value < 0) return "Operations used more cash than they brought in. How is the company covering the gap?";
  if (income != null && cash?.value != null && income > cash.value) return "Profit was higher than cash from operations. Are customers taking longer to pay?";
  if (growth != null && growth > 0) return "Did revenue grow because the company sold more, raised prices or bought another business?";
  return "Which customers or products account for most of the company’s revenue?";
}

function metricContext(metric: FinancialMetric, period: ResearchPeriod) {
  const value = metric.value;
  if (value === null) return "No comparable figure was available in this filing.";
  if (metric.key === "revenue_growth") {
    return growthSentence(value, metric.label === "Net revenue growth", period);
  }
  if (metric.key === "operating_margin") {
    return value < 0 ? `The company lost about ${Math.abs(value).toFixed(1)} cents from operations for each dollar of sales.` : `About ${value.toFixed(1)} cents per dollar of sales remained as operating profit.`;
  }
  if (metric.key === "operating_cash_flow") {
    if (metric.question.startsWith("How much cash moved")) return metric.definition;
    return value > 0 ? "Day-to-day operations brought in more cash than they used." : value < 0 ? "Day-to-day operations used more cash than they brought in." : "Operations generated no net cash.";
  }
  if (metric.key === "net_income") {
    return value > 0 ? "The company made a profit after expenses and taxes." : value < 0 ? "The company reported a net loss." : "The company broke even.";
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
        <p className="ui-label text-muted-foreground">{metric.label}</p>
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

type ReportProps = { ticker: string };

export function CompanyFundamentals({ ticker }: ReportProps) {
  return <Suspense fallback={<p role="status">Loading financial research…</p>}>
    <DatedFundamentals ticker={ticker} />
  </Suspense>;
}

function applyReportOption(key: "as_of" | "period", value: string) {
  const url = new URL(window.location.href);
  if (value) url.searchParams.set(key, value);
  else url.searchParams.delete(key);
  window.history.replaceState(null, "", url);
}

const applyDate = (date: string) => applyReportOption("as_of", date);
const setPeriod = (period: ResearchPeriod) => applyReportOption("period", period);

function DatedFundamentals({ ticker }: ReportProps) {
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

function FinancialReport({ ticker, appliedDate, today }: ReportProps & { appliedDate: string; today: string }) {
  const section = useReportSection();
  const historical = Boolean(appliedDate && appliedDate < today);
  const showRisk = section === "risks" && !historical;
  // Load on first use and keep the draft and any running check across tabs.
  const [riskOpened, setRiskOpened] = useState(showRisk);
  if (showRisk && !riskOpened) setRiskOpened(true);
  // The draft form may not have mounted when the browser first follows the hash.
  useEffect(() => {
    if (section === "financials" && window.location.hash === "#research-questions") {
      document.getElementById("research-questions")?.scrollIntoView();
    }
  }, [section]);
  const [valuationDate, setValuationDate] = useState<string | null>(null);
  const showValuation = section === "valuation" || section === "compare";
  if (showValuation && valuationDate !== appliedDate) setValuationDate(appliedDate);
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
  const params = useSearchParams();
  const period = PERIODS.find(option => option.key === params.get("period"))?.key;
  const editingQuestions = params.get("edit_questions") === "1";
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
  const key = reportPath(ticker, period, appliedDate);
  const { data, error, isLoading, mutate } = useSWR<ResearchSnapshot>(key, fetchReport, {
    revalidateOnFocus: false,
    shouldRetryOnError: false,
    dedupingInterval: 60_000,
  });
  const usage = useSyncExternalStore(subscribeChoice, getChoice, () => "disabled" as const);
  const overview = section === "overview";
  const financials = section === "financials";
  useEffect(() => { startResearch(); }, []);
  useEffect(() => {
    if (!(overview || financials) || data?.status !== "available" || error) return;
    function viewed() {
      if (document.visibilityState !== "visible") return;
      recordVisit("report");
      recordMilestone("report");
    }
    viewed();
    document.addEventListener("visibilitychange", viewed);
    return () => document.removeEventListener("visibilitychange", viewed);
  }, [data, error, usage, overview, financials]);
  const { data: profile } = useSWR<CompanyProfile | null>(
    !historical && data?.status !== "unsupported" ? `/api/research/companies/${encodeURIComponent(ticker)}/profile` : null,
    fetcher,
    { revalidateOnFocus: false, shouldRetryOnError: false, dedupingInterval: 60_000 },
  );
  const reportedPeriod = data?.period ?? period ?? "ttm";
  const defaults = data?.status === "available" && !error
    ? ["revenue_growth", "net_income", "operating_cash_flow", "revenue"].flatMap(key => {
      const metric = data.metrics.find(m => m.key === key);
      if (!metric || metric.value === null || !metric.sources.length || !data.period_end) return [];
      return [{ ...metric, value: metric.value, period: reportedPeriod, period_end: data.period_end, as_of: data.as_of }];
    }).slice(0, 3) : [];
  const periodLabel = reportedPeriod === "quarterly" ? "Quarter ended" : reportedPeriod === "ttm" ? "12 months ended" : "Financial year ended";
  const history = data?.history ?? [];
  const available = data?.status === "available" && !error;
  const lead = overview && available ? reportLead(data.metrics, reportedPeriod) : null;
  const usedAnnual = period === undefined && !appliedDate && reportedPeriod === "annual";
  const name = profile?.name || data?.company_name || ticker;
  const status = <>
        {isLoading && <div className="space-y-3" role="status"><p className="text-sm text-muted-foreground">Reading financial filings…</p><div className="grid grid-cols-2 gap-3 sm:grid-cols-3">{[1, 2, 3].map((item) => <div key={item} className="h-28 animate-pulse border border-border/60 bg-muted/40" />)}</div></div>}
        {error && <div className="border border-border p-4"><p className="text-sm text-foreground">We couldn&apos;t load the financial filings.</p><p className="mt-1 text-xs text-muted-foreground">The data source may be temporarily unavailable.</p><Button variant="outline" className="mt-3" onClick={() => void mutate()}>Try again</Button></div>}
        {data?.status === "unsupported" && !error && (
          <p className="text-sm leading-relaxed text-muted-foreground">Financial research is currently available for companies we can match to US SEC filings. We don&apos;t have coverage for this ticker yet. <a className="underline" href="#risks">Open the risk check</a>.</p>
        )}
        {data?.status === "unavailable" && !error && (
          <div className="space-y-3"><p className="text-sm leading-relaxed text-muted-foreground">No complete comparable {reportedPeriod === "ttm" ? "four-quarter period" : reportedPeriod === "quarterly" ? "quarter" : "financial year"} was available by {dateLabel(data.as_of)}. </p>
            {reportedPeriod !== "annual" && <Button variant="outline" onClick={() => setPeriod("annual")}>View financial year instead</Button>}
          </div>
        )}

  </>;

  return (
    <section className={styles.report} aria-label="Company financial research">
      {sections.map(item => <span className="absolute scroll-mt-32" key={item} id={item.toLowerCase()} />)}
      <header className={styles.heading}>
        <Link href="/research" className={styles.search}><Search className="size-3.5" /> Search companies</Link>
        <div className={styles.identity}>
          <p className={styles.eyebrow}>{ticker}{!historical && profile?.exchange && " · " + profile.exchange}</p>
          <h1>{name}</h1>
          {lead && <p className={styles.lead} aria-live="polite">{lead}</p>}
          {!historical && profile && <div className={styles.meta}>
            {profile.industry && <span>{profile.industry}</span>}
            {overview && profile.description && <details className={styles.description}>
              <summary>About the business</summary>
              <p>{profile.description} <span>· Yahoo Finance</span></p>
            </details>}
            <a href={profile.filings_url} target="_blank" rel="noreferrer">SEC filings <ArrowUpRight /></a>
          </div>}
        </div>
        <div className={styles.follow} id="follow-company">
          <FollowCompany ticker={ticker} defaults={defaults} historical={historical} period={period}
            questions={questions} restoreQuestions={setQuestions} />
          {questions.length > 0 && <a className="mt-2 inline-block text-xs underline" href="#research-questions">Review questions ({questions.length})</a>}
        </div>
      </header>
      <nav className={styles.tabs} aria-label="Company research">
        {sections.map(item => <a key={item} href={"#" + item.toLowerCase()}
          aria-current={section === item.toLowerCase() ? "page" : undefined}>{item}</a>)}
      </nav>
      {appliedDate && <div className={styles.notice}>
        <span>Only filings available by <strong>{dateLabel(appliedDate)}</strong> · Company names and tickers are current.</span>
        <button onClick={() => applyDate("")}>Back to latest filings</button>
      </div>}

      {(overview || financials) && <>
        <div className={styles.period}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {available && <span>{periodLabel} {data.period_end && dateLabel(data.period_end)}</span>}
            {available && data.source_url && data.filed_at && <a href={data.source_url} target="_blank" rel="noreferrer">
              Filed {dateLabel(data.filed_at)} <ArrowUpRight /></a>}
          </div>
          <div className="flex items-center gap-2">
            <div role="group" className={styles.switches} aria-label="Financial period">
              {PERIODS.map(option => <button key={option.key} aria-pressed={reportedPeriod === option.key} onClick={() => {
                if (reportedPeriod !== option.key) setPeriod(option.key);
              }}>{option.label}</button>)}
            </div>
            <InfoTip label="Financial period">A quarter covers three months. Last 12 months ends at the latest reported quarter. Financial year uses the annual report. The trend chart always shows full financial years.</InfoTip>
          </div>
        </div>
        {available && usedAnnual && <p className={styles.fallback}>We couldn’t verify the latest 12 months, so these figures cover the last reported financial year.</p>}
        <div aria-live="polite">{status}</div>
      </>}

      {overview && available && <>
        <div className={styles.spread}>
          <div className={styles.summary}>
            <h2>Business at a glance</h2>
            <dl>
              {["revenue", "revenue_growth", "net_income", "operating_cash_flow"].map(key => {
                const metric = data.metrics.find(item => item.key === key);
                if (!metric) return null;
                return <div key={key}>
                  <dt>{metric.label}<InfoTip label={metric.label}>{metric.definition}</InfoTip></dt>
                  <dd className={metric.value !== null && metric.value < 0 ? styles.loss : ""}>
                    {metric.value === null ? "—" : metricValue(metric)}
                  </dd>
                  {(key === "operating_cash_flow" || metric.value === null) && <dd>{metricContext(metric, reportedPeriod)}</dd>}
                </div>;
              })}
            </dl>
            <a className={styles.more} href="#financials">See all financials <ArrowRight /></a>
          </div>
          {history.length > 0 ? <AnnualTrends key={appliedDate} history={history} /> :
            <div className={styles.chart}><h2>Annual trends</h2><p className="mt-3 text-sm">No annual figures are available for this date.</p></div>}
        </div>
        <div className={styles.watch}>
          <div><p className={styles.eyebrow}>What to look into</p><p>{watchQuestion(data.metrics)}</p></div>
          <a href={historical ? "#history" : "#risks"}>{historical ? "See past results" : "Check risks"} <ArrowRight /></a>
        </div>
        <p className={styles.sources}>Source: SEC filings. Figures in US dollars. Annual trends use full financial years.</p>
      </>}

      {financials && <div className="space-y-5">
        {available && (<>
            <p className="text-sm text-muted-foreground">Choose up to three figures to follow. You can edit each question before saving.</p>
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
          <h3 className="type-title text-2xl">Questions to revisit · {questions.length}/3</h3>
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

      </div>}
      {section === "history" && <div className={styles.sheet}>
        <h2>Financial history</h2>
        {!historical && history.length >= 4 && <Link className={styles.more} href={`/time-machine?company=${encodeURIComponent(ticker)}`}>
          Replay three years of {ticker} in Time Machine <ArrowRight />
        </Link>}
        <p className="mt-2 text-sm text-muted-foreground">Pick a date to see what the company had reported by then. The date applies across the report.</p>
        <form className={styles.date} key={appliedDate} onSubmit={event => {
          event.preventDefault();
          applyDate(String(new FormData(event.currentTarget).get("date")));
        }}>
          <label htmlFor="research-date"><CalendarDays className="size-4" /> Research as of</label>
          <input id="research-date" name="date" type="date" required max={today} defaultValue={appliedDate || today} />
          <Button type="submit" variant="outline">View</Button>
          {appliedDate && <a href="#overview">View overview <ArrowRight /></a>}
        </form>
        {error || isLoading || data?.status === "unsupported" ? status : <HistoryTable history={history} />}
        <p className="mt-4 text-xs text-muted-foreground">A dash means the figure wasn’t available. Reporting definitions can change across years.</p>
      </div>}
      {valuationDate === appliedDate && <div hidden={!showValuation} className="product-panel">
        {data?.status === "unsupported" ? <p className="p-5 text-sm">Valuation isn’t available for this company.</p>
          : <CompanyValuation key={appliedDate} ticker={ticker} cutoff={appliedDate} comparing={section === "compare"} />}
      </div>}
      {section === "risks" && historical && <div className={styles.sheet}>
        <h2>Risk checks use current information</h2>
        <p className="my-4 text-sm">Return to the latest filings to run a risk check for {ticker}.</p>
        <Button onClick={() => applyDate("")}>Use latest filings</Button>
      </div>}
      {riskOpened && <div hidden={!showRisk}><RiskCheck ticker={ticker} /></div>}
    </section>
  );
}

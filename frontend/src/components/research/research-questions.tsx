import { metricValue, type ResearchQuestion } from "@/lib/research-intent";
import { FollowFigures } from "./follow-figures";

const periods = { annual: "Year", quarterly: "Quarter", ttm: "12 months" };

function shortDate(date: string) {
  return new Date(date + "T00:00:00Z").toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
}

export function Finding({ item }: { item: ResearchQuestion }) {
  return <div className="space-y-1 text-xs leading-relaxed text-muted-foreground">
    <p><span className="font-medium text-foreground">{item.label}: {metricValue(item)}</span> · {periods[item.period]} ended {shortDate(item.period_end)} · As of {shortDate(item.as_of)}</p>
    <div className="flex flex-wrap gap-x-3 gap-y-1">
      {item.sources.map(source => <a key={source.url + source.period_end} href={source.url} target="_blank" rel="noreferrer" className="text-primary underline underline-offset-2">
        Filed {shortDate(source.filed_at)} ↗
      </a>)}
    </div>
  </div>;
}

export function ResearchQuestions({ questions }: { questions: ResearchQuestion[] }) {
  if (!questions.length) return null;
  return <section aria-label="Questions from research" className="my-4 space-y-3 border-l-2 border-primary/40 pl-4">
    <h3 className="ui-label text-primary">Questions from research</h3>
    {questions.map((item, index) => <div key={index} className="space-y-1">
      <p className="break-words text-sm text-foreground">{item.question}</p>
      <Finding item={item} />
    </div>)}
    <p className="text-xs text-muted-foreground">These are reference figures, not alert thresholds.</p>
  </section>;
}

export function ResearchSummary({ questions }: { questions: ResearchQuestion[] }) {
  if (!questions.length) return null;
  return <div className="rounded-lg bg-muted/60 px-4 pt-3 text-sm">
    <FollowFigures questions={questions} />
    <details className="mt-2 border-t border-border">
      <summary className="cursor-pointer py-2.5 font-medium text-primary">Questions and filings</summary>
      <div className="flow-root"><ResearchQuestions questions={questions} /></div>
    </details>
  </div>;
}

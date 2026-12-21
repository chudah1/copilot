import { metricValue, questionId, type ResearchQuestion } from "@/lib/research-intent";

export function figurePeriod(item: ResearchQuestion) {
  const period = { quarterly: "Quarter", ttm: "12 months", annual: "Year" }[item.period];
  const prefix = ["current_ratio", "deposits"].includes(item.key) ? "As of" : period + " ended";
  const date = new Date(item.period_end).toLocaleDateString("en-GB", { dateStyle: "medium", timeZone: "UTC" });
  return prefix + " " + date;
}

export function FollowFigures({ questions }: { questions: ResearchQuestion[] }) {
  const period = figurePeriod(questions[0]);
  const shared = questions.every(q => figurePeriod(q) === period);
  return <div className="text-left text-sm">
    {shared && <p className="mb-1 text-xs text-muted-foreground">{period}</p>}
    <dl className="space-y-1">
      {questions.map(item => <div key={questionId(item)} className="flex justify-between gap-3">
        <dt>{item.label}{!shared && <span className="block text-xs text-muted-foreground">{figurePeriod(item)}</span>}</dt>
        <dd className="font-medium tabular-nums">{metricValue(item)}</dd>
      </div>)}
    </dl>
  </div>;
}

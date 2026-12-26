import { ArrowRight, ArrowUpRight } from "lucide-react";
import { useState } from "react";
import { dateLabel } from "@/components/research/annual-trends";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { comparedValues } from "@/lib/following";
import { exampleChange } from "@/lib/idea-example";
import type { IdeaCompany } from "@/lib/research-ideas";
import type { ResearchSnapshot } from "@/lib/research-report";
import styles from "./idea-follow.module.css";

type Example = { company: IdeaCompany; change: NonNullable<ReturnType<typeof exampleChange>> };

function Comparison({ example: { company, change }, close }: { example: Example; close: () => void }) {
  const [reviewed, setReviewed] = useState(false);
  const { before, after, percent, label } = change;
  const amount = Math.abs(percent) < 0.1 ? "less than 0.1" : Math.abs(percent).toLocaleString("en-GB", { maximumFractionDigits: 1 });
  const [prior, latest] = comparedValues(
    { key: "revenue", unit: "USD", value: before.revenue },
    { key: "revenue", unit: "USD", value: after.revenue },
  );
  const filings = [...new Map([after.source, before.source].map(s => [s.url, s])).values()];

  return <DialogContent className="max-h-[90dvh] gap-3 overflow-y-auto p-5 [overflow-wrap:anywhere] sm:max-w-lg sm:gap-4 sm:p-7">
    <div>
      <p className="mb-2 pr-8 text-sm font-medium text-primary">Example update · {company.name}</p>
      <DialogTitle className="text-balance font-sans text-2xl font-semibold tracking-tight">
        Annual {label.toLowerCase()} {percent > 0 ? "rose" : "fell"} {amount}%
      </DialogTitle>
    </div>
    <DialogDescription>Past results only. Nothing will be saved.</DialogDescription>
    <div className={styles.example}>
      <div className={styles.figures}>
        <div><strong>{prior}</strong><span>Year to <time dateTime={before.period_end}>{dateLabel(before.period_end)}</time></span></div>
        <ArrowRight size={16} aria-label="changed to" />
        <div><strong>{latest}</strong><span>Year to <time dateTime={after.period_end}>{dateLabel(after.period_end)}</time></span></div>
      </div>
      <div className={styles.filings}>
        {filings.map(s => <a key={s.url} href={s.url} target="_blank" rel="noreferrer">
          SEC filing · {dateLabel(s.filed_at)} <ArrowUpRight size={14} />
        </a>)}
      </div>
    </div>
    <div className="leading-relaxed" role="status">
      {reviewed ? <>
        <p className="font-semibold">Example reviewed</p>
        <p>We’d compare the next annual result with {latest}, the figure you just reviewed.</p>
      </> : <>
        <p>These totals cover the whole company. They don’t explain why revenue changed.</p>
        <p className="mt-2 font-semibold">What to check next</p>
        <p>{company.check}</p>
      </>}
    </div>
    <Button className="min-h-11" onClick={() => reviewed ? close() : setReviewed(true)}>
      {reviewed ? "Done" : "Mark example as reviewed"}
    </Button>
  </DialogContent>;
}

export function ExampleUpdate({ companies, reports }: {
  companies: IdeaCompany[]; reports: { data?: ResearchSnapshot }[];
}) {
  // Freeze both the company and figures when opened, even if another report arrives.
  const [sample, setSample] = useState<Example | null>(null);
  let available: Example | null = null;
  for (const [i, company] of companies.entries()) {
    const change = exampleChange(company, reports[i].data);
    if (change) {
      available = { company, change };
      break;
    }
  }
  if (!sample && !available) return null;
  const close = () => setSample(null);
  return <Dialog open={!!sample} onOpenChange={open => { if (!open) close(); }}>
    <button type="button" className={styles.preview} aria-haspopup="dialog" onClick={() => setSample(available)}>
      Try an example update
    </button>
    {sample && <Comparison example={sample} close={close} />}
  </Dialog>;
}

"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, Check, Mail } from "lucide-react";
import type { BusinessStory } from "@/lib/business-stories";
import { prepareReport } from "@/lib/report-request";
import styles from "./home.module.css";

export function FeaturedQuestion({ choices, answer, art, children }: Pick<BusinessStory, "choices" | "answer"> & {
  art: React.ReactNode; children: React.ReactNode;
}) {
  const [choice, choose] = useState<number | null>(null);
  const panel = useRef<HTMLDivElement>(null);
  return <section className={styles.feature} aria-labelledby="business-question">
    <div>
      <div className={styles.byline}>
        <span>Business stories · 2025</span>
        <Link href="/stories">All stories <ArrowRight size={15} /></Link>
      </div>
      <h2 id="business-question">Did McDonald’s collect more in rent or royalties?</h2>
      <div className={styles.choices} role="group" aria-labelledby="business-question">
        {choices.map((name, i) => <button key={name} aria-pressed={choice === i} data-correct={choice !== null && i === answer}
          onClick={() => {
            choose(i);
            requestAnimationFrame(() => panel.current?.scrollIntoView({ block: "nearest" }));
          }}>{choice !== null && i === answer && <Check size={16} aria-hidden />}{name}</button>)}
      </div>
    </div>
    <div className={styles.reveal} ref={panel}>
      {choice === null && art}
      <div role="status" aria-atomic="true">
        {choice !== null && <>
          <strong>{choice === answer ? "That’s right." : "It was " + choices[answer].toLowerCase() + "."}</strong>
          {children}
        </>}
      </div>
    </div>
  </section>;
}

const examples = [
  { label: "Your reason", title: "What needs to stay true?",
    body: "Each year, check how much Apple earns from services and how much cash the business generates. A rise in sales alone won’t answer both questions." },
  { label: "What changed", title: "Sales rose, but cash flow fell.",
    body: "In 2025, Apple’s services revenue rose from $96.2B to $109.2B. Cash from operations fell from $118.3B to $111.5B." },
  { label: "Your decision", title: "Does the reason still hold?",
    body: "Services grew by 13.5%, but operating cash flow fell by 5.7%. How does that change your view?" },
];

// Fixed teaching example. USD millions, fiscal years 2020–2025; see linked 10-Ks.
const measures = [
  { label: "Sales", amounts: [274515, 365817, 394328, 383285, 391035, 416161],
    title: "Are sales growing?", insight: "Apple’s sales rose by $25.1 billion in 2025. Services accounted for just over half of that increase." },
  { label: "Profit", amounts: [57411, 94680, 99803, 96995, 93736, 112010],
    title: "How much did Apple keep?", insight: "Apple kept about $27 in profit for every $100 in sales in 2025, up from $24 the year before." },
  { label: "Cash flow", amounts: [80674, 104038, 122151, 110543, 118254, 111482],
    title: "Did more cash come in?", insight: "Despite higher sales and profit, Apple generated $6.8 billion less cash from operations in 2025 than in 2024." },
];
const billions = (millions: number) => "$" + (millions / 1000).toFixed(1) + "B";

export function ExampleReport() {
  const [selected, setSelected] = useState(0);
  const { label, amounts, title, insight } = measures[selected];
  const peak = Math.max(...amounts);
  return (
    <div className={styles.example}>
      <div>
        <p className={styles.kicker}>Following a company</p>
        <h2>What changed since you last looked?</h2>
        <p className={styles.description}>Pick a figure to follow, even if you don’t own shares. When Apple reports again, you can get the new number by email.</p>
        <div className={styles.email} aria-live="polite">
          <span><Mail size={16} aria-hidden /> Sample email · Apple’s 2025 results</span>
          <p>{label === "Cash flow" ? "Operating cash flow" : label} {amounts[5] > amounts[4] ? "rose" : "fell"} from <strong>{billions(amounts[4])}</strong> in 2024 to <strong>{billions(amounts[5])}</strong> in 2025.</p>
        </div>
        <Link href="/research/AAPL" onNavigate={() => void prepareReport("AAPL")} className={styles.link}>Explore Apple’s report <ArrowRight size={17} /></Link>
      </div>
      <article className={styles.report} aria-label="Apple financial report example">
        <div className={styles.reportHead}>
          <strong>Apple Inc. <span>AAPL</span></strong>
          <span>FY 2020–2025</span>
        </div>
        <div className={styles.options} role="group" aria-label="Apple financial measure">
          {measures.map((m, index) => <button key={m.label} aria-pressed={index === selected} onClick={() => setSelected(index)}>{m.label}</button>)}
        </div>
        <div className={styles.chart} role="group" aria-label={label === "Cash flow" ? "Operating cash flow" : label}>
          {amounts.map((value, i) => <div key={i}>
            <span>{billions(value)}</span>
            <div style={{ height: (value / peak * 72) + "%" }} />
            <span>{2020 + i}</span>
          </div>)}
        </div>
        <div aria-live="polite" className={styles.insight}><h3>{title}</h3><p>{insight}</p></div>
        <div className={styles.sources}>Apple annual reports
          <a href="https://www.sec.gov/Archives/edgar/data/320193/000032019322000108/aapl-20220924.htm" target="_blank" rel="noreferrer">2022 <ArrowUpRight size={13} /></a>
          <a href="https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm" target="_blank" rel="noreferrer">2025 <ArrowUpRight size={13} /></a>
        </div>
      </article>
    </div>
  );
}

export function PositionExamples() {
  const [active, setActive] = useState(0);
  const [decision, setDecision] = useState("");
  const { title, body } = examples[active];
  return <>
    <div className={styles.options} role="group" aria-label="Example of monitoring a position">
      {examples.map(({ label }, i) => <button key={label} onClick={() => setActive(i)} aria-pressed={i === active}>{label}</button>)}
    </div>
    <div className={styles.demo}>
      <div className={styles.note}>
        <p className={styles.kicker}>Example note · Apple · 2024</p>
        <blockquote>“I own Apple because I expect its services business to keep growing and bring in more cash.”</blockquote>
      </div>
      <div className={styles.step} aria-live="polite">
        <h3>{title}</h3>
        <p>{body}</p>
        {active < 2 ? <button className={styles.link} onClick={() => setActive(active + 1)}>
          {active === 0 ? "See what changed" : "Review the evidence"} <ArrowRight size={17} />
        </button> : <>
          <div className={styles.answers}>
            {["Still holds", "Weaker", "No longer holds"].map(choice =>
              <button key={choice} aria-pressed={decision === choice} onClick={() => setDecision(choice)}>{choice}</button>)}
          </div>
          <p className={styles.feedback}>{decision ? `You chose “${decision}”. In your portfolio, this decision stays with your note and the evidence you reviewed.` : "Try a decision here. Nothing is saved."}</p>
        </>}
      </div>
    </div>
  </>;
}

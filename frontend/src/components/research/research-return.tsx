"use client";

import Link from "next/link";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { comparedValues, figureUpdate } from "@/lib/following";
import { chooseResearchReturn, type ResearchReturn } from "@/lib/research-return";
import { dateLabel } from "./annual-trends";
import { figurePeriod } from "./follow-figures";
import { useSavedIdeas } from "./saved-ideas";
import { useCheckExposure } from "./use-check-exposure";
import { useFollowing } from "./use-following";
import { useOutstandingDecision } from "./use-outstanding-decision";
import { QuietComparison } from "./quiet-comparison";
import styles from "./research-return.module.css";

export function useReturningResearch() {
  const auth = useAuth();
  const ideas = useSavedIdeas();
  const companies = useFollowing();
  const loading = auth.isLoading || ideas.isLoading || companies.isLoading;
  const missing = !!(ideas.error || companies.error);
  const item = loading || !auth.isAuthenticated ? null : chooseResearchReturn(
    ideas.error ? [] : ideas.data ?? [], companies.error ? [] : companies.data ?? [],
  );
  return { item, missing, loading, retry: () => {
    if (ideas.error) void ideas.mutate();
    if (companies.error) void companies.mutate();
  } };
}

export function useResearchLead() {
  const research = useReturningResearch();
  const { decision, isLoading } = useOutstandingDecision();
  return { ...research, item: isLoading || decision ? null : research.item, decision, loading: isLoading || research.loading };
}

type Decision = { title: string; href: string; detail?: string };

export function ResearchLead({ item, decision, heading: Heading = "h2", id }: {
  item: ResearchReturn | null; decision?: Decision | null; heading?: "h1" | "h2"; id?: string;
}) {
  const check = useCheckExposure(decision || !item || item.kind === "saved" ? null :
    item.kind === "gap" ? "seen_gap" : item.kind === "update" ? "seen_update" : "seen_quiet");
  if (!item && !decision) return null;
  const change = !decision && item?.kind === "update" ? item : null;
  const note = change?.idea?.next_check ?? change?.company?.next_check;
  const label = decision ? "Portfolio review" : change ? "New filing" :
    item?.kind === "saved" ? "Saved question" : item?.kind === "gap" ? "Check incomplete" : "Following";
  const action = decision ? "Review evidence" : change ? "Review update" : item?.kind === "gap" ? "Open research" : "Continue research";
  return <section className={styles.lead} aria-label="Pick up where you left off" ref={check}>
    <div className={styles.label}>{label}
      {!decision && item?.kind === "quiet" && item.checkedAt && <span>Checked {dateLabel(item.checkedAt.slice(0, 10))}</span>}
    </div>
    <Heading className={styles.title} id={id}>{decision?.title ?? item?.question}</Heading>
    {decision ? <p>{decision.detail}</p> : change ? <Update item={change} />
      : item?.kind === "gap" ? <p>We couldn’t verify the latest figures for this question.</p>
      : item?.kind === "quiet" ? <p>No change in the figures you follow for this question.</p>
      : <p>{item?.idea?.idea.companies.map(c => c.name).join(" · ")}</p>}
    {note && <p><strong>Your note:</strong> <span>{note}</span></p>}
    <div className={styles.actions}>
      <Link className={styles.action} href={decision?.href ?? item!.href} prefetch={false}>{action} <ArrowRight size={16} /></Link>
      {!decision && item?.kind === "quiet" && !item.gap && <QuietComparison item={item} />}
      {change && <a href={change.latest.sources[0].url} target="_blank" rel="noreferrer">
        Filing · {dateLabel(change.latest.sources[0].filed_at)} <ArrowUpRight size={15} />
      </a>}
    </div>
  </section>;
}

function Update({ item }: { item: ResearchReturn & { kind: "update" } }) {
  const { prior, latest } = item;
  const [before, after] = comparedValues(prior, latest);
  return <>
    <div className={styles.figures}>
      <span>{item.name} · {latest.label}</span>
      <div>{prior.value === latest.value ? "Unchanged at " : <>{before} <ArrowRight size={18} /><span className="sr-only">to</span></>}
        <strong>{after}</strong>
      </div>
      <small>{prior.period_end === latest.period_end ? figureUpdate(prior, latest) : figurePeriod(prior)} · {figurePeriod(latest)}</small>
    </div>
    {item.gap && <p>Some other figures couldn’t be checked.</p>}
  </>;
}

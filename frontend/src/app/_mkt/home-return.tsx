"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { useFollowing } from "@/components/research/use-following";
import { ResearchStart } from "@/components/research/idea-search";
import { useWeeklyChallenge } from "@/components/stories/use-weekly-challenge";
import { comparedValues, featuredChange, figureUpdate, followingFeed, quietComparison } from "@/lib/following";
import { instantCompany } from "@/lib/ticker-matches";
import { figurePeriod } from "@/components/research/follow-figures";
import { challengePath } from "@/lib/time-machine-challenge";
import { SearchExamples } from "./stress-test-search";
import styles from "./home.module.css";

export function HomeResearch({ children }: { children: React.ReactNode }) {
  const { data, error } = useFollowing();
  const feed = !error && data?.length ? followingFeed(data) : null;
  return <>
    <p>Start with a question or look up a stock. {!feed && <span>No account needed.</span>}</p>
    <ResearchStart ideaFirst={!feed}>
      {children}
      {!feed && <SearchExamples />}
    </ResearchStart>
    {feed && <HomeShortcuts feed={feed} />}
  </>;
}

function HomeShortcuts({ feed }: { feed: ReturnType<typeof followingFeed> }) {
  const week = useWeeklyChallenge();
  const change = featuredChange(feed);
  if (!change) {
    const comparison = week && quietComparison(feed, week.weekIndex);
    return <div className={styles.returning}>
      {comparison && <Link href={comparison.href} prefetch={false}>{comparison.question}</Link>}
      <Link href="/research">View companies you follow</Link>
    </div>;
  }
  const { ticker, prior, latest } = change;
  const [before, after] = comparedValues(prior, latest);
  return <div className={styles.returning}>
    <Link href={"/research?company=" + encodeURIComponent(ticker)} prefetch={false}>
      <span>{instantCompany(ticker)?.name ?? ticker} · {latest.label}{" "}
        {prior.value === latest.value ? "unchanged at " : <>{before} <span aria-hidden>→</span><span className="sr-only">to</span>{" "}</>}<strong>{after}</strong>
      </span>
    </Link>
    <span>{prior.period_end === latest.period_end && figureUpdate(prior, latest) + " · "}{figurePeriod(latest)}</span>
    {feed.updates.length > 1 && <Link href="/research">See updates from all {feed.updates.length} companies</Link>}
  </div>;
}

export function WeeklyMystery() {
  const current = useWeeklyChallenge();
  return <>
    <div>
      <p className={styles.kicker}>{current?.done ? "Time Machine" : "This week’s mystery" + (current ? " · " + current.year : "")}</p>
      <h2 id="archive-title">{current?.done ? "You played this week’s mystery." : "Would you have invested?"}</h2>
      <p>{current?.done ? `The next challenge opens on ${current.nextDate}.`
        : current?.clue ?? "Read an old annual report, make your call and see what happened three years later."}</p>
    </div>
    <Link href={current && !current.done ? challengePath(current.id) : "/time-machine"}>
      {current?.done ? "Explore the archive" : "Play the mystery"} <ArrowRight size={17} />
    </Link>
  </>;
}

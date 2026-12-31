"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { ResearchLead, useResearchLead } from "@/components/research/research-return";
import { ResearchStart } from "@/components/research/idea-search";
import { useWeeklyChallenge } from "@/components/stories/use-weekly-challenge";
import { challengePath } from "@/lib/time-machine-challenge";
import { SearchExamples } from "./stress-test-search";
import styles from "./home.module.css";

export function HomeResearch({ children }: { children: React.ReactNode }) {
  const { item, decision, missing, retry } = useResearchLead();
  const returning = !!(item || decision);
  return <>
    {returning ? <div className="mb-6">
      <ResearchLead item={item} decision={decision} id="home-title" heading="h1" />
    </div> : <>
      <h1 id="home-title">Find the businesses<br />behind a trend.</h1>
      <p>Start with a question or look up a stock. <span>No account needed.</span></p>
    </>}
    {missing && <p role="status">Some saved research didn’t load. <button className="underline" onClick={retry}>Retry</button></p>}
    <ResearchStart ideaFirst={!returning}>
      {children}
      {!returning && <SearchExamples />}
    </ResearchStart>
  </>;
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

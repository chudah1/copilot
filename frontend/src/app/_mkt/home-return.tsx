"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { useFollowing } from "@/components/research/use-following";
import { useWeeklyChallenge } from "@/components/stories/use-weekly-challenge";
import { followingFeed } from "@/lib/following";
import { challengePath } from "@/lib/time-machine-challenge";
import { SearchExamples } from "./stress-test-search";
import styles from "./home.module.css";

export function HomeShortcuts() {
  const { data, error } = useFollowing();
  if (error || !data?.length) return <SearchExamples />;
  const { updates } = followingFeed(data);
  const single = updates.length === 1 ? updates[0].row.ticker : null;
  const label = single ? `See what changed at ${single}`
    : updates.length ? `See updates from ${updates.length} companies` : "View companies you follow";
  return <div className={styles.examples}>
    <Link href={single ? "/research?company=" + encodeURIComponent(single) : "/research"}>{label} <ArrowRight size={15} /></Link>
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

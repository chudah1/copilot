import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { stories, type BusinessStory } from "@/lib/business-stories";
import { StoryArt } from "./story-art";
import { WeeklyLink } from "./weekly-link";
import { ArchiveClock } from "./archive-clock";
import styles from "./stories.module.css";

export function StoryList({ items = stories, reasons }: { items?: BusinessStory[]; reasons?: Map<string, string> }) {
  return <ul className={styles.grid}>
    {items.map(story => <li key={story.slug}>
      <Link href={"/stories/" + story.slug} className={styles.tile}>
        <StoryArt ticker={story.ticker} />
        <span className={styles.label}>{story.compare ? story.company + " & " + story.compare.company : story.company} <ArrowRight size={17} /></span>
        <span className={styles.title}>{story.title}</span>
        {reasons?.has(story.slug) && <span className={styles.reason}>{reasons.get(story.slug)}</span>}
      </Link>
    </li>)}
  </ul>;
}

export function TimeMachineLink() {
  return <WeeklyLink><ArchiveClock /></WeeklyLink>;
}

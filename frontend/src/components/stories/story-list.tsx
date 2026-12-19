import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { stories, type BusinessStory } from "@/lib/business-stories";
import { StoryArt } from "./story-art";
import { WeeklyLink } from "./weekly-link";
import { ArchiveClock } from "./archive-clock";
import styles from "./stories.module.css";

export function StoryList({ items = stories }: { items?: BusinessStory[] }) {
  return <ul className={styles.grid}>
    {items.map(story => <li key={story.slug}>
      <Link href={"/stories/" + story.slug} className={styles.tile}>
        <StoryArt ticker={story.ticker} />
        <span className={styles.label}>{story.compare ? story.company + " & " + story.compare.company : story.company} <ArrowRight size={17} /></span>
        <span className={styles.title}>{story.title}</span>
      </Link>
    </li>)}
  </ul>;
}

export function StoryShelf() {
  return <section aria-label="Business stories" className={styles.shelf}>
    <div className={styles.bar}>
      <h2>Business stories</h2>
      <Link href="/stories">All stories <ArrowRight size={16} /></Link>
    </div>
    <StoryList items={stories.slice(0, 3)} />
    <TimeMachineLink />
  </section>;
}

export function TimeMachineLink() {
  return <WeeklyLink><ArchiveClock /></WeeklyLink>;
}

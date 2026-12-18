import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { stories, type BusinessStory } from "@/lib/business-stories";
import { StoryArt } from "./story-art";
import { ArchiveClock } from "./archive-clock";
import styles from "./stories.module.css";

export function StoryList({ items = stories }: { items?: BusinessStory[] }) {
  return <ul className={styles.grid}>
    {items.map(story => <li key={story.slug}>
      <Link href={"/stories/" + story.slug} className={styles.tile}>
        <StoryArt ticker={story.ticker} />
        <span className={styles.label}>{story.company} <ArrowRight size={17} /></span>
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
  return <Link href="/time-machine" className={styles.invite}>
    <ArchiveClock />
    <span><span className={styles.label}>Time Machine</span>
      <span className={styles.title}>Would you have invested back then?</span></span>
    <span>Pick a company <ArrowRight size={17} /></span>
  </Link>;
}

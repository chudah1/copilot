"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, Search, X } from "lucide-react";
import { getStory, stories, storyMatches, topics, type Topic } from "@/lib/business-stories";
import { StoryArt } from "./story-art";
import { StoryList } from "./story-list";
import styles from "./stories.module.css";

const featured = getStory("how-spotify-makes-money")!;

export function StoryLibrary() {
  const [query, setQuery] = useState("");
  const [topic, setTopic] = useState<Topic | "All">("All");
  const browsing = !query.trim() && topic === "All";
  const matches = browsing ? stories.filter(item => item !== featured)
    : stories.filter(item => (topic === "All" || item.topic === topic) && storyMatches(item, query));
  return <>
    <div className={styles.tools}>
      <div role="group" aria-label="Story topics">
        {(["All", ...topics] as const).map(label =>
          <button key={label} aria-pressed={topic === label} onClick={() => setTopic(label)}>{label}</button>)}
      </div>
      <label>
        <Search aria-hidden size={18} />
        <input type="search" aria-label="Search stories" placeholder="Company, ticker or topic"
          value={query} onChange={event => setQuery(event.target.value)} />
        {query && <button aria-label="Clear search" onClick={() => setQuery("")}><X size={17} /></button>}
      </label>
    </div>
    <p className="sr-only" role="status">{browsing ? stories.length : matches.length} {matches.length === 1 ? "story" : "stories"}</p>
    {browsing && <Link href={"/stories/" + featured.slug} className={styles.feature}>
      <StoryArt ticker={featured.ticker} />
      <div>
        <span className={styles.label}>Featured story · {featured.topic}</span>
        <h2>{featured.title}</h2>
        <p>{featured.intro}</p>
        <span className={styles.read}>Read the story <ArrowRight size={17} /></span>
      </div>
    </Link>}
    {matches.length ? <StoryList items={matches} /> : <div className={styles.empty}>
      <h2>No matching stories</h2>
      <p>Try another search or look up a company in Research.</p>
      <div>
        <button onClick={() => { setQuery(""); setTopic("All"); }}>Show all stories</button>
        <Link href="/research">Search companies <ArrowRight size={16} /></Link>
      </div>
    </div>}
  </>;
}

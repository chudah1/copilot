"use client";

import { Suspense, useEffect } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { FollowingList, useFollowing } from "@/components/research/following";
import { SavedIdeas, useSavedIdeas } from "@/components/research/saved-ideas";
import { ResearchStart } from "@/components/research/idea-search";
import { ResearchLead, useResearchLead } from "@/components/research/research-return";
import { StoryShelf } from "@/components/stories/story-library";
import { startResearch } from "@/lib/research-timing";
import { hasIdeaChange } from "@/lib/research-ideas";
import { StressTestSearch } from "../_mkt/stress-test-search";
import styles from "./research.module.css";

function ResearchLibrary({ featured }: { featured?: string }) {
  const ticker = useSearchParams().get("company")?.toUpperCase();
  const { isAuthenticated, isLoading } = useAuth();
  const { data } = useFollowing();
  const ideas = useSavedIdeas();
  if (!ticker || !/^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(ticker)) {
    const ideasFirst = ideas.data?.some(row => row.tracks?.some(hasIdeaChange));
    return <>
      {ideasFirst && <SavedIdeas featured={featured} />}
      <FollowingList full />
      {!ideasFirst && <SavedIdeas featured={featured} />}
    </>;
  }
  if (isLoading) return <p role="status">Loading companies…</p>;
  if (!isAuthenticated) {
    const next = encodeURIComponent(`/research?company=${ticker}`);
    return <Link className="underline" href={`/login?next=${next}`}>Sign in to see your saved figures for {ticker}</Link>;
  }
  return <>
    {data && !data.some(row => row.ticker === ticker) && <p role="status">
      You’re not following {ticker} on this account. <Link className="underline" href={`/research/${ticker}`}>Open the report</Link>
    </p>}
    <FollowingList key={ticker} full company={ticker} />
    <SavedIdeas />
  </>;
}

function ResearchContent() {
  const company = useSearchParams().get("company");
  const { item, decision } = useResearchLead();
  const { data, isLoading, error } = useFollowing();
  const ideas = useSavedIdeas();
  const returning = Boolean(decision || data?.length || ideas.data?.length || isLoading || error || ideas.error);
  useEffect(() => { startResearch(); }, []);

  return <div className={styles.page}>
    {!company && (item || decision) && <div className="mb-7">
      <ResearchLead item={item} decision={decision} />
    </div>}
    <header className={returning ? styles.compact : styles.intro}>
      <div>
        <h1>{returning ? "Research" : "Understand the business before you invest."}</h1>
        {!returning && <p>Look up a company’s results or ask what’s behind the news.</p>}
      </div>
      <ResearchStart><StressTestSearch showExamples={!returning} /></ResearchStart>
    </header>
    <ResearchLibrary featured={company ? undefined : item?.idea?.id} />
    <StoryShelf />
  </div>;
}

export default function ResearchLandingPage() {
  return <Suspense><ResearchContent /></Suspense>;
}

"use client";

import { Suspense, useEffect } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { FollowingList, useFollowing } from "@/components/research/following";
import { StoryShelf } from "@/components/stories/story-list";
import { startResearch } from "@/lib/research-timing";
import { StressTestSearch } from "../_mkt/stress-test-search";
import styles from "./research.module.css";

function FollowingFromEmail() {
  const ticker = useSearchParams().get("company")?.toUpperCase();
  const { isAuthenticated, isLoading } = useAuth();
  const { data } = useFollowing();
  if (!ticker || !/^[A-Z0-9][A-Z0-9._-]{0,19}$/.test(ticker)) return <FollowingList full />;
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
  </>;
}

export default function ResearchLandingPage() {
  const { data, isLoading, error } = useFollowing();
  const returning = Boolean(data?.length || isLoading || error);
  useEffect(() => { startResearch(); }, []);

  return <div className={styles.page}>
    <header className={returning ? styles.compact : styles.intro}>
      <div>
        <h1>{returning ? "Company research" : "Understand the business before you invest."}</h1>
        {!returning && <p>Look up a US filing to see how sales, profit and cash flow have changed. Follow the figures you care about, even if you don’t own shares.</p>}
      </div>
      <StressTestSearch showExamples={!returning} />
    </header>
    <Suspense><FollowingFromEmail /></Suspense>
    <StoryShelf />
  </div>;
}

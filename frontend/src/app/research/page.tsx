"use client";

import { useEffect } from "react";
import { FollowingList, useFollowing } from "@/components/research/following";
import { StoryShelf } from "@/components/stories/story-list";
import { startResearch } from "@/lib/research-timing";
import { StressTestSearch } from "../_mkt/stress-test-search";
import styles from "./research.module.css";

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
    <FollowingList full />
    <StoryShelf />
  </div>;
}

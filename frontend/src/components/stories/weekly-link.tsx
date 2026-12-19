"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { challengePath } from "@/lib/time-machine-challenge";
import { useWeeklyChallenge } from "./use-weekly-challenge";
import styles from "./stories.module.css";

export function WeeklyLink({ children }: { children: React.ReactNode }) {
  const current = useWeeklyChallenge();
  return <Link href={current && !current.done ? challengePath(current.id) : "/time-machine"} className={styles.invite}>
    {children}
    <span><span className={styles.label}>Time Machine</span>
      <span className={styles.title}>{current?.done ? `Next mystery: ${current.nextDate}` : "Would you have invested back then?"}</span></span>
    <span>{current?.done ? "Explore the archive" : "Play this week’s mystery"} <ArrowRight size={17} /></span>
  </Link>;
}

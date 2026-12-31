"use client";

import { useState } from "react";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { comparedValues } from "@/lib/following";
import { ideaFeed, ideasEndpoint, savedIdeaPath, type SavedIdea } from "@/lib/research-ideas";
import styles from "./saved-ideas.module.css";

export function useSavedIdeas() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  return useSWR(isAuthenticated && !isLoading ? [ideasEndpoint, sessionVersion] : null,
    () => api.get<SavedIdea[]>(ideasEndpoint), { shouldRetryOnError: false });
}

export function SavedIdeas({ updatesOnly = false, featured }: { updatesOnly?: boolean; featured?: string }) {
  const { data, error, mutate } = useSavedIdeas();
  const [all, setAll] = useState(false);
  if (error && !data && !updatesOnly) return <p role="alert" className="my-6 text-sm">
    Your saved ideas couldn’t load. <button className="underline" onClick={() => void mutate()}>Retry</button>
  </p>;
  if (!data?.length) return null;
  const feed = ideaFeed(data.filter(row => row.id !== featured));
  if (!feed.length) return null;
  const updates = feed.filter(item => item.changes.length);
  if (updatesOnly && !updates.length) return null;
  const rows = updatesOnly ? updates : feed;
  const limit = updatesOnly ? 3 : Math.max(3, updates.length);
  return <section className={styles.list} id="saved-ideas" aria-labelledby="saved-heading">
    <h2 id="saved-heading">{updatesOnly ? "Idea updates" : "Saved ideas"}</h2>
    {(all ? rows : rows.slice(0, limit)).map(({ row: { id, idea, tracks }, changes, gap }) => {
      const first = changes[0];
      const companies = tracks?.length ? tracks : idea.companies;
      const name = first && idea.companies.find(c => c.ticker === first.ticker)?.name;
      return <Link key={id} href={savedIdeaPath(id)} prefetch={false}>
        <div>
          <span>{idea.question}</span>
          <small>{first?.latest
            ? (name || first.ticker) + " · " + first.latest.label + " " + comparedValues(first.reviewed, first.latest).join(" → ")
            : companies.map(c => c.ticker).join(" · ")}</small>
        </div>
        {first ? <small className={styles.update}>{changes.length} {changes.length === 1 ? "update" : "updates"}</small>
          : gap ? <small className={styles.gap}>Check unavailable</small>
          : tracks?.length ? <small>Following {tracks.length} {tracks.length === 1 ? "company" : "companies"}</small> : null}
        <ArrowRight size={16} aria-hidden />
      </Link>;
    })}
    {rows.length > limit && <button aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? "Show fewer" : "Show all " + rows.length + " ideas"}
    </button>}
  </section>;
}

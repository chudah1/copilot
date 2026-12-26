"use client";

import { useState } from "react";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ideasEndpoint, savedIdeaPath, type SavedIdea } from "@/lib/research-ideas";
import styles from "./saved-ideas.module.css";

export function useSavedIdeas() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  return useSWR(isAuthenticated && !isLoading ? [ideasEndpoint, sessionVersion] : null,
    () => api.get<SavedIdea[]>(ideasEndpoint), { shouldRetryOnError: false });
}

export function SavedIdeas() {
  const { data, error, mutate } = useSavedIdeas();
  const [all, setAll] = useState(false);
  if (error && !data) return <p role="alert" className="my-6 text-sm">
    Your saved ideas couldn’t load. <button className="underline" onClick={() => void mutate()}>Retry</button>
  </p>;
  if (!data?.length) return null;
  return <section className={styles.list} id="saved-ideas" aria-labelledby="saved-heading">
    <h2 id="saved-heading">Saved ideas</h2>
    {(all ? data : data.slice(0, 3)).map(({ id, idea }) =>
      <Link key={id} href={savedIdeaPath(id)} prefetch={false}>
        <span>{idea.question}</span>
        <small>{idea.companies.map(c => c.ticker).join(" · ")}</small>
        <ArrowRight size={16} aria-hidden />
      </Link>)}
    {data.length > 3 && <button aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? "Show fewer" : "Show all " + data.length + " ideas"}
    </button>}
  </section>;
}

"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, LoaderCircle } from "lucide-react";
import { api } from "@/lib/api";
import { recordVisit } from "@/lib/activation";
import { startResearch } from "@/lib/research-timing";
import { draftPath, examples, ideaPath, ideasEndpoint, rememberIdea, type ResearchIdea } from "@/lib/research-ideas";
import styles from "./idea-search.module.css";

export function useResearchQuestion() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function explore(input: string) {
    if (active.current) return;
    const question = input.trim();
    if (question.length < 5 || question.length > 500) {
      setError(question.length < 5 ? "Add a little more detail about the business or trend."
        : "Shorten your question to 500 characters or fewer.");
      return;
    }
    const request = new AbortController();
    active.current = request;
    setWorking(true);
    setError("");
    startResearch();
    recordVisit("research_started");
    try {
      const idea = await api.post<ResearchIdea>(ideasEndpoint + "/explore", { question }, { signal: request.signal });
      if (request.signal.aborted) return;
      const path = draftPath(rememberIdea(idea));
      if (window.location.pathname === ideaPath) window.history.pushState(null, "", path);
      else router.push(path);
    } catch (cause) {
      if (request.signal.aborted) return;
      const message = cause instanceof Error ? cause.message : "";
      setError(/rate limit|too many/i.test(message) ? "You’ve reached the question limit. Try again later."
        : /^(We couldn’t|Try a question)/.test(message) ? message : "We couldn’t open this idea. Please try again.");
    } finally {
      if (active.current === request) {
        active.current = null;
        setWorking(false);
      }
    }
  }
  return { error, working, explore, clearError: () => setError("") };
}

export function IdeaSearch({ initial = "", compact = false }: { initial?: string; compact?: boolean }) {
  const [question, setQuestion] = useState(initial);
  const { error, working, explore, clearError } = useResearchQuestion();
  const field = useRef<HTMLTextAreaElement>(null);

  function submit(input: string) {
    setQuestion(input);
    if (input.trim().length < 5) field.current?.focus();
    void explore(input);
  }

  return <div className={styles.search}>
    <form onSubmit={event => { event.preventDefault(); submit(question); }}>
      <textarea aria-label="Your question" maxLength={500} ref={field} value={question} readOnly={working}
        placeholder="How does Apple make money from services?" rows={2}
        onChange={event => { setQuestion(event.target.value); clearError(); }}
        onKeyDown={event => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit(question);
          }
        }} />
      <div>
        <span>{question.length > 420 ? question.length + " / 500" : "Leave out personal details."}</span>
        <button type="submit" disabled={working}>{working ? <>Checking… <LoaderCircle className="motion-safe:animate-spin" size={17} /></>
          : <>Ask <ArrowRight size={17} /></>}</button>
      </div>
    </form>
    {working && <p role="status">Researching your question…</p>}
    {error && <p role="alert">{error}</p>}
    <div className={styles.examples}>
      {!compact && <strong>Try a question</strong>}
      {examples.slice(0, compact ? 1 : examples.length).map(example =>
        <button key={example} type="button" disabled={working} onClick={() => submit(compact ? "Who powers AI data centres?" : example)}>
          {compact ? "Try: Who powers AI data centres?" : example} <ArrowRight size={15} aria-hidden />
        </button>)}
      {compact && <Link href={ideaPath}>More examples</Link>}
    </div>
  </div>;
}

export function ResearchStart({ children, ideaFirst = false }: { children: ReactNode; ideaFirst?: boolean }) {
  const [selected, setIdea] = useState<boolean>();
  const idea = selected ?? ideaFirst;
  return <div className={styles.start}>
    <div className={styles.modes} role="group" aria-label="Start research with">
      <button aria-pressed={idea} onClick={() => setIdea(true)}>Ask a question</button>
      <button aria-pressed={!idea} onClick={() => setIdea(false)}>Find a company</button>
    </div>
    {idea ? <IdeaSearch compact /> : children}
  </div>;
}

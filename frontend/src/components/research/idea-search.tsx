"use client";

import { useCallback, useEffect, useId, useRef, useState, useTransition, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, LoaderCircle } from "lucide-react";
import { api } from "@/lib/api";
import { recordVisit } from "@/lib/activation";
import { startResearch } from "@/lib/research-timing";
import { draftPath, examples, findIdeaDraft, ideaPath, ideasEndpoint, rememberIdea, validIdea, type ResearchIdea } from "@/lib/research-ideas";
import styles from "./idea-search.module.css";

export function useResearchQuestion() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [opening, startTransition] = useTransition();
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function explore(input: string) {
    if (active.current || opening) return;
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
      const inWorkspace = window.location.pathname === ideaPath;
      let draft = findIdeaDraft(question);
      if (!draft) {
        if (!inWorkspace) router.prefetch(ideaPath);
        const idea = await api.post<ResearchIdea>(ideasEndpoint + "/explore", { question }, { signal: request.signal });
        if (request.signal.aborted) return;
        if (!validIdea(idea)) throw new Error("We couldn’t check the sources for this answer. Please try again.");
        draft = rememberIdea(idea);
      }
      const path = draftPath(draft);
      if (inWorkspace) window.history.pushState(null, "", path);
      else startTransition(() => router.push(path));
    } catch (cause) {
      if (request.signal.aborted) return;
      const message = cause instanceof Error ? cause.message : "";
      setError(/rate limit|too many/i.test(message) ? "You’ve reached the question limit. Try again later."
        : /^(We couldn’t|Try a question)/.test(message) ? message : "We couldn’t answer that question. Please try again.");
    } finally {
      if (active.current === request) {
        active.current = null;
        setWorking(false);
      }
    }
  }
  return { error, working: working || opening, explore, clearError: () => setError("") };
}

// The browser may already have accepted input before React attaches the form.
export function useResearchField<T extends HTMLInputElement | HTMLTextAreaElement>(initial = "") {
  const field = useRef<T | null>(null);
  const [text, setText] = useState<string | null>(null);
  const attach = useCallback((node: T | null) => {
    field.current = node;
    if (node) setText(node.value);
  }, []);
  return { field, attach, ready: text !== null, value: text ?? initial, setText };
}

export function IdeaSearch({ initial = "", compact = false, onUnchanged }: {
  initial?: string; compact?: boolean; onUnchanged?: () => void;
}) {
  const { field, attach, ready, value: question, setText: setQuestion } = useResearchField<HTMLTextAreaElement>(initial);
  const { error, working, explore, clearError } = useResearchQuestion();

  function submit(input: string) {
    if (onUnchanged && input.trim() === initial) return onUnchanged();
    setQuestion(input);
    if (input.trim().length < 5) field.current?.focus();
    void explore(input);
  }

  return <div className={styles.search}>
    <form onSubmit={event => { event.preventDefault(); submit(question); }}>
      <textarea aria-label="Your question" maxLength={500} ref={attach} value={question} readOnly={working}
        placeholder="What was Apple’s latest annual revenue?" rows={2}
        onChange={event => { setQuestion(event.target.value); clearError(); }}
        onKeyDown={event => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            submit(question);
          }
        }} />
      <div>
        <span>{question.length > 420 ? question.length + " / 500" : "Leave out personal details."}</span>
        <button type="submit" disabled={!ready || working}>{working ? <>Checking… <LoaderCircle className="motion-safe:animate-spin" size={17} /></>
          : <>Ask <ArrowRight size={17} /></>}</button>
      </div>
    </form>
    {working && <p role="status">Working on your answer…</p>}
    {error && <p role="alert">{error}</p>}
    <div className={styles.examples}>
      {!compact && <strong>Try a question</strong>}
      {(compact ? ["Who powers AI data centres?"] : examples).map(example =>
        <button key={example} type="button" disabled={!ready || working} onClick={() => submit(example)}>
          {compact && "Try: "}{example} <ArrowRight size={15} aria-hidden />
        </button>)}
      {compact && <Link href={ideaPath}>More examples</Link>}
    </div>
  </div>;
}

export function ResearchStart({ children, ideaFirst = false }: { children: ReactNode; ideaFirst?: boolean }) {
  const group = useId();
  // Native controls and CSS work before React loads. Once the user switches
  // modes, unmount the old form to cancel any request still in flight.
  const [selected, setSelected] = useState<"question" | "company">();
  return <div className={styles.start}>
    <div className={styles.modes} role="radiogroup" aria-label="Start research with">
      <label><input type="radio" name={group} value="question" defaultChecked={ideaFirst}
        onChange={() => setSelected("question")} />Ask a question</label>
      <label><input type="radio" name={group} value="company" defaultChecked={!ideaFirst}
        onChange={() => setSelected("company")} />Find a company</label>
    </div>
    {selected !== "company" && <div className={styles.questionPanel}><IdeaSearch compact /></div>}
    {selected !== "question" && <div className={styles.companyPanel}>{children}</div>}
  </div>;
}

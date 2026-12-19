"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Check, Link2 } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import { prepareFollow } from "@/lib/following";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { startResearch } from "@/lib/research-timing";
import { recordVisit } from "@/lib/activation";
import { useFollowing } from "@/components/research/use-following";
import { storyQuestion, type BusinessStory, type StoryReport, type WatchTarget } from "@/lib/business-stories";
import styles from "./stories.module.css";

export function CopyLink() {
  const [status, setStatus] = useState("");
  async function copy() {
    const url = window.location.origin + window.location.pathname;
    try {
      await navigator.clipboard.writeText(url);
      setStatus("Link copied");
    } catch {
      setStatus(url);
    }
  }
  return <div className={styles.copy}>
    <button onClick={copy}><Link2 size={16} /> Copy link</button>
    <span role="status">{status}</span>
  </div>;
}

export function Guess({ story, children }: { story: BusinessStory; children: React.ReactNode }) {
  const [choice, choose] = useState<number | null>(null);
  return <section className={styles.guess}>
    <fieldset>
      <legend>{story.guess}</legend>
      <div>
        {story.choices.map((option, i) =>
          <button key={option} aria-pressed={choice === i} data-correct={choice !== null && story.answer === i}
            onClick={() => choose(i)}>
            {choice !== null && story.answer === i && <Check aria-hidden size={15} />}{option}
          </button>)}
      </div>
    </fieldset>
    <details open={choice !== null} onToggle={event => {
      if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: "nearest" });
      else choose(null);
    }}>
      <summary><span>Show answer</span><span>Hide answer</span></summary>
      <div role="status">
        {choice !== null && <strong>{choice === story.answer ? "That’s right." : "The answer: " + story.choices[story.answer] + "."}</strong>}
        {children}
      </div>
    </details>
  </section>;
}

export function FollowStory({ story, compare }: { story: WatchTarget; compare?: BusinessStory["compare"] }) {
  const { isAuthenticated, isLoading } = useAuth();
  const { data } = useFollowing();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const report = "/research/" + story.ticker;
  const existing = data?.find(row => row.ticker === story.ticker);
  const tracking = existing?.questions.some(q => q.key === story.watch.key);
  async function follow() {
    setBusy(true);
    setError("");
    startResearch();
    try {
      const result = await api.get<StoryReport>("/api/research/companies/" + story.ticker + "?period=ttm");
      const question = storyQuestion(story, result);
      if (!question) {
        setError("This figure isn’t available for the latest 12 months. Open the company report to see what’s available.");
        setBusy(false);
        return;
      }
      const next = prepareFollow(story.ticker, [question], "");
      if (!isAuthenticated) recordVisit("follow_auth");
      router.push(isAuthenticated ? next : (REGISTRATION_OPEN ? "/register?" : "/login?") + new URLSearchParams({ next }));
    } catch {
      setError("Couldn’t prepare this figure. Try again or open the company report.");
      setBusy(false);
    }
  }
  return <section className={styles.follow}>
    <p className={styles.label}>What to watch next</p>
    <h2>{story.watch.question}</h2>
    <p>{tracking ? "You already follow this figure." : existing
      ? "You already follow this company. You can change your questions in the report."
      : "Start with the latest 12 months. New figures will appear in Following when the company reports."}</p>
    <div>
      {tracking ? <Link className={styles.primary} href={`/research?company=${story.ticker}`}>View Following <ArrowRight size={16} /></Link> :
        !existing && <button className={styles.primary} onClick={follow} disabled={busy || isLoading}>
          {busy ? "Checking filings…" : "Follow " + story.watch.label.toLowerCase()} <ArrowRight size={16} />
        </button>}
      <Link href={report} onClick={startResearch}>Research {story.company} <ArrowRight size={16} /></Link>
      {compare && <Link href={report + "?compare=" + compare.ticker + "#compare"} onClick={startResearch}>Compare {story.company} and {compare.company} <ArrowRight size={16} /></Link>}
    </div>
    {error && <p role="alert">{error}</p>}
  </section>;
}

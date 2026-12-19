"use client";

import { useRef, useState, useSyncExternalStore } from "react";
import useSWR from "swr";
import { SlidersHorizontal } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { stories, topics, type Topic } from "@/lib/business-stories";
import { discoverStories, knownTopics, readGuestTopics } from "@/lib/story-discovery";
import { useFollowing } from "@/components/research/use-following";
import { useWeeklyChallenge } from "./use-weekly-challenge";
import styles from "./stories.module.css";

const guestKey = "penkeep:story-topics:v1";
function subscribe(refresh: () => void) {
  window.addEventListener("storage", refresh);
  window.addEventListener(guestKey, refresh);
  return () => {
    window.removeEventListener("storage", refresh);
    window.removeEventListener(guestKey, refresh);
  };
}
function snapshot() {
  try { return localStorage.getItem(guestKey); } catch { return null; }
}

type Preferences = { story_topics: Topic[] };
const settings = "/api/settings";

export function useDiscovery() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const weekly = useWeeklyChallenge();
  const following = useFollowing();
  const account = useSWR(isAuthenticated && !isLoading ? [settings, sessionVersion] : null,
    () => api.get<Preferences>(settings), { shouldRetryOnError: false });
  const guest = useSyncExternalStore(subscribe, snapshot, () => null);
  const selected = isLoading ? [] : isAuthenticated ? knownTopics(account.data?.story_topics) : readGuestTopics(guest);
  const picks = isLoading || !weekly ? [] : discoverStories(selected, following.data ?? [], weekly.weekIndex);

  async function save(next: Topic[]) {
    if (isAuthenticated) {
      await account.mutate(async () => {
        const updated = await api.put<Preferences>(settings, { story_topics: next });
        if (!Array.isArray(updated.story_topics)) throw new Error("Topics not saved");
        return updated;
      }, { revalidate: false });
    } else {
      if (next.length) localStorage.setItem(guestKey, JSON.stringify(next));
      else localStorage.removeItem(guestKey);
      window.dispatchEvent(new Event(guestKey));
    }
  }

  return {
    reasons: new Map(picks.map(p => [p.story.slug, p.reason])),
    ordered: [...picks.map(p => p.story), ...stories.filter(item => !picks.some(p => p.story === item))],
    editor: <TopicEditor key={isAuthenticated + ":" + sessionVersion} selected={selected} save={save}
      account={isAuthenticated} loading={isLoading || account.isLoading}
      failed={!!account.error && !account.data} retry={() => void account.mutate().catch(() => {})} />,
  };
}

function TopicEditor({ selected, save, account, loading, failed, retry }: {
  selected: Topic[]; save: (next: Topic[]) => Promise<void>; account: boolean;
  loading: boolean; failed: boolean; retry: () => void;
}) {
  const [draft, setDraft] = useState<Topic[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  function close() {
    setDraft(null);
    setError(false);
    trigger.current?.focus();
  }
  return <>
    <button ref={trigger} className={styles.edit} type="button" disabled={loading} aria-disabled={busy} aria-expanded={draft !== null}
      onClick={() => !busy && (draft ? close() : setDraft(selected))}>
      <SlidersHorizontal size={15} aria-hidden />{selected.length ? "Edit interests" : "Choose interests"}
    </button>
    {draft && <div className={styles.interests}>{failed ? <p role="alert">Couldn’t load your interests. <button onClick={() => { close(); retry(); }}>Try again</button></p> :
      <form onSubmit={async event => {
        event.preventDefault();
        setBusy(true);
        setError(false);
        try { await save(draft); close(); } catch { setError(true); } finally { setBusy(false); }
      }}>
        <fieldset disabled={busy}>
          <legend>Which stories should we show first?</legend>
          <div>{topics.map(topic => <label key={topic}>
            <input type="checkbox" checked={draft.includes(topic)} onChange={e =>
              setDraft(e.target.checked ? [...draft, topic] : draft.filter(t => t !== topic))} />
            {topic}
          </label>)}</div>
          <p>{account ? "These choices also help pick a story for your Following digest. They won’t turn on emails." : "Saved in this browser only. Uncheck all topics to reset the list."}</p>
          <div>
            <button type="submit">{busy ? "Saving…" : "Save interests"}</button>
            <button type="button" onClick={close}>Cancel</button>
          </div>
        </fieldset>
        {error && <p role="alert">{account ? "Couldn’t save your interests. Try again." : "Couldn’t save on this browser. Check your storage settings."}</p>}
      </form>}</div>}
  </>;
}

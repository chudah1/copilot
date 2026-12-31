"use client";

import Link from "next/link";
import { useId, useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { UserPreferences } from "@/types";

type Choice = UserPreferences["idea_email"];
const settings = "/api/settings";

// Before separate idea delivery, company alerts covered followed ideas too.
export function ideaEmail(prefs: UserPreferences): Choice {
  return prefs.idea_email ?? (prefs.following_alerts ? "changes" : "app");
}

function paused(prefs: UserPreferences, value: Choice) {
  return value !== "app" && (!prefs.email_enabled || value === "digest" && prefs.digest_frequency === "none");
}

export function IdeaEmailChoice({ prefs, value, onChange, disabled }: {
  prefs: UserPreferences; value: Choice; onChange: (choice: Choice) => void; disabled?: boolean;
}) {
  const hint = useId();
  const message = !prefs.email_enabled ? "Email is off. Updates still appear in Research."
    : prefs.digest_frequency === "none" ? "Digests are off. Choose a digest schedule to receive one." : "";
  return <div className="min-w-0">
    <label className="block text-sm font-medium text-foreground">
      Updates for all ideas you follow
      <select className="mt-1 block min-h-11 w-full min-w-0 rounded-md border border-input bg-card px-2 text-base font-normal sm:w-72"
        aria-describedby={message ? hint : undefined}
        value={value} onChange={event => onChange(event.target.value as Choice)} disabled={disabled}>
        <option value="app">In app only</option>
        <option value="changes" disabled={paused(prefs, "changes")}>Email when figures change</option>
        <option value="digest" disabled={paused(prefs, "digest")}>Include in my digest</option>
      </select>
    </label>
    {message && <p id={hint} className="mt-1 text-sm text-muted-foreground">{message}</p>}
  </div>;
}

export function useResearchPreferences() {
  const { sessionVersion, isLoading, isAuthenticated } = useAuth();
  return useSWR(!isLoading && isAuthenticated ? [settings, sessionVersion] : null,
    () => api.get<UserPreferences>(settings), { shouldRetryOnError: false });
}

export function IdeaEmailPreference() {
  const { data, error, mutate, isValidating } = useResearchPreferences();
  const [choice, setChoice] = useState<Choice>();
  const [state, setState] = useState<"idle" | "saving" | "failed" | "saved">("idle");
  const link = <Link className="inline-flex min-h-11 items-center text-primary underline underline-offset-4"
    href={data && (!data.email_enabled || data.digest_frequency === "none")
      ? "/settings#digest-schedule" : "/settings#idea-emails"}>Email settings</Link>;
  if (error) return <div role="alert">Couldn’t load your email choice.{" "}
    <button className="min-h-11 underline" type="button" disabled={isValidating} onClick={() => void mutate()}>Retry</button> · {link}
  </div>;
  if (!data) return null;
  const current = ideaEmail(data);

  async function save(value: Choice) {
    setState("saving");
    try {
      await mutate(async () => {
        const updated = await api.put<UserPreferences>(settings, { idea_email: value });
        if (updated.idea_email !== value) throw new Error("Choice not saved");
        return updated;
      }, { revalidate: false });
      setChoice(undefined);
      setState("saved");
    } catch {
      setState("failed");
    }
  }

  return <div className="min-w-0 max-w-full text-sm">
    <div className="flex flex-wrap items-end gap-x-4">
      <IdeaEmailChoice prefs={data} value={choice ?? current} disabled={state === "saving"}
        onChange={value => { setChoice(value); setState("idle"); }} />
      {choice && choice !== current && !paused(data, choice) && <button type="button" onClick={() => void save(choice)}
        disabled={state === "saving"} className="min-h-11 font-medium text-primary hover:underline">
        {state === "saving" ? "Saving…" : "Save choice"}
      </button>}
      {link}
    </div>
    {state === "failed" && <p className="text-destructive" role="alert">Couldn’t save your choice. Try again.</p>}
    {state === "saved" && <p className="text-primary" role="status">Choice saved for all ideas you follow.</p>}
  </div>;
}

"use client";

import Link from "next/link";
import { Mail } from "lucide-react";
import { useState } from "react";
import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { UserPreferences } from "@/types";

const settings = "/api/settings";

export function FollowDigest() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  const { data, error, mutate, isValidating } = useSWR(
    isAuthenticated && !isLoading ? [settings, sessionVersion] : null,
    () => api.get<UserPreferences>(settings), { shouldRetryOnError: false });
  const [state, setState] = useState<"idle" | "saving" | "failed" | "saved">("idle");
  if (isValidating && state === "idle" || (!data && !error)) return null;
  const frequency = data?.digest_frequency;
  const preferences = <Link className="text-primary underline underline-offset-4" href="/settings#following-emails">Email settings</Link>;
  if (!data || error || !data.email_enabled || !frequency || frequency === "none") {
    return <p className="text-sm text-muted-foreground">
      {data?.email_enabled === false ? "Email is off. " : frequency === "none" ? "Digests are off. " : ""}
      {preferences}
    </p>;
  }
  if (data.following_digest) return state === "saved" ? <p role="status" className="text-sm">
    Your {frequency} digest now includes all companies you follow. {preferences}
  </p> : null;

  async function enable() {
    setState("saving");
    try {
      await mutate(async () => {
        const updated = await api.put<UserPreferences>(settings, { following_digest: true });
        if (!updated.following_digest) throw new Error("Preference not saved");
        return updated;
      }, { revalidate: false });
      setState("saved");
    } catch {
      setState("failed");
    }
  }
  return <div className="border-t border-border pt-2 text-sm">
    <button type="button" className="inline-flex min-h-11 items-center gap-2 text-left text-primary hover:underline disabled:opacity-60"
      disabled={state === "saving"} onClick={enable}>
      <Mail size={16} className="shrink-0" aria-hidden />
      {state === "saving" ? "Saving…" : `Include all companies I follow in my ${frequency} digest`}
    </button>
    {state === "failed" && <p role="alert" className="text-destructive">Couldn’t update your digest. Try again.</p>}
  </div>;
}

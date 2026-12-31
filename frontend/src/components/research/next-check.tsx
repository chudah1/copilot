"use client";

import { useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Follow } from "@/lib/following";
import { ideasEndpoint, type SavedIdea } from "@/lib/research-ideas";
import { followingEndpoint } from "./use-following";

type Saved = SavedIdea | Follow;
type Props = { saved: Saved; reviewed?: boolean };

function path(saved: Saved) {
  return "id" in saved ? ideasEndpoint + "/" + encodeURIComponent(saved.id)
    : followingEndpoint + "/" + encodeURIComponent(saved.ticker);
}

export function NextCheck(props: Props) {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  if (!isAuthenticated || isLoading) return null;
  return <Editor key={sessionVersion + path(props.saved) + props.saved.created_at} {...props} session={sessionVersion} />;
}

function Editor({ saved, reviewed, session }: Props & { session: number }) {
  const { mutate } = useSWRConfig();
  const [open, setOpen] = useState<boolean>();
  const [draft, setDraft] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const note = saved.next_check ?? "";
  const value = draft ?? note;
  const editing = open ?? (reviewed && !note);

  function close() {
    // Dismissing an earlier manual draft shouldn't hide the post-review prompt.
    setOpen(reviewed ? false : undefined);
    setDraft(undefined);
    setError("");
  }

  async function save(next_check: string | null) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.put<Saved>(path(saved) + "/next-check", { next_check });
      if (!active.current) return;
      if (path(response) !== path(saved) || response.created_at !== saved.created_at || response.next_check !== next_check) {
        throw new Error("Unexpected note response");
      }
      // A review or filing refresh can finish first. Only amend this note,
      // never restore a removed follow or replace newer figures.
      const patch = <T extends Saved,>(row: T) => path(row) === path(saved) && row.created_at === saved.created_at
        && (row.next_check ?? "") === note ? { ...row, next_check } : row;
      const endpoint = "id" in saved ? ideasEndpoint : followingEndpoint;
      await Promise.all([
        mutate([endpoint, session], (list?: Saved[]) => list?.map(patch), { revalidate: false }),
        "id" in saved && mutate([ideasEndpoint, saved.id, session],
          (row?: SavedIdea) => row && patch(row), { revalidate: false }),
      ]);
      close();
    } catch {
      setError("Couldn’t save your note. Try again.");
    } finally { setBusy(false); }
  }

  const link = "min-h-10 text-sm font-medium text-primary hover:underline disabled:opacity-60";
  return <div className="min-w-0 text-sm">
    {editing ? <form className="space-y-2" onSubmit={event => {
      event.preventDefault();
      if (value.trim()) void save(value.trim());
    }}>
      <label className="block font-medium">What would you want to check next?
        <input className="mt-2 block h-11 w-full min-w-0 rounded border bg-background px-3 text-base font-normal"
          type="text" maxLength={240} autoComplete="off" value={value} disabled={busy}
          onChange={event => setDraft(event.target.value)} />
      </label>
      <div className="flex flex-wrap items-center gap-x-4">
        <button className={link} disabled={busy || !value.trim() || value.trim() === note} type="submit">
          {busy ? "Saving…" : "Save note"}
        </button>
        <button className={link} type="button" disabled={busy} onClick={close}>Cancel</button>
        <span className="text-xs text-muted-foreground">Private. This won’t change your alerts.</span>
      </div>
    </form> : note ? <>
      <p className="font-medium">Next time</p>
      <p className="mt-1 [overflow-wrap:anywhere]">{note}</p>
      <div className="flex gap-4">
        <button className={link} type="button" disabled={busy} onClick={() => setOpen(true)}>Edit note</button>
        <button className={link} type="button" disabled={busy} onClick={() => void save(null)}>Remove note</button>
      </div>
    </> : <button className={link} type="button" onClick={() => setOpen(true)}>Add a note for next time</button>}
    {error && <p role="alert" className="text-destructive">{error}</p>}
  </div>;
}

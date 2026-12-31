"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { X } from "lucide-react";
import { getChoice, recordVisit, setChoice, subscribeChoice } from "@/lib/activation";
import { useAuth } from "@/lib/auth";

function useChoice() {
  return useSyncExternalStore(subscribeChoice, getChoice, () => "disabled" as const);
}

function Explanation() {
  return (
    <p className="text-sm leading-relaxed text-muted-foreground">
      With your permission, we use a random browser ID for 90 days to count visits, reports, signups,
      follows, saved reasons, checks, comparisons, reviews and decisions when you return. We group counts by the investing style
      you choose and time your first report and follow.{" "}
      <Link className="text-primary underline underline-offset-2" href="/privacy#usage">How it works</Link>
    </p>
  );
}

function Choices({ choice }: { choice: ReturnType<typeof getChoice> }) {
  const [failed, setFailed] = useState(false);
  return (
    <div>
      <div className="grid grid-cols-2 gap-2" role="group" aria-label="Optional usage data">
        {(["decline", "allow"] as const).map(value => (
          <button key={value} type="button" aria-pressed={choice === value}
            onClick={() => setFailed(!setChoice(value === "allow"))}
            className="min-h-11 rounded-lg border border-input px-4 text-sm font-medium text-primary hover:border-primary aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground">
            {value === "allow" ? "Allow" : "Decline"}
          </button>
        ))}
      </div>
      {failed && <p role="alert" className="mt-2 text-sm text-destructive">This browser couldn’t save your choice.</p>}
    </div>
  );
}

export function UsageChoice() {
  const path = usePathname();
  const choice = useChoice();
  const { isAuthenticated } = useAuth();
  const [dismissed, setDismissed] = useState(false);
  const research = path === "/research" || path.startsWith("/research/");
  const eligible = research || path === "/" || path === "/stories" || path.startsWith("/stories/") || path === "/time-machine";
  useEffect(() => {
    if (choice !== "allow" || !(eligible || /^\/(dashboard|digests|journal|connect|onboarding)(\/|$)/.test(path))) return;
    function visit() {
      recordVisit("visit");
      if (path.startsWith("/research/")) recordVisit("research_started");
    }
    visit();
    document.addEventListener("visibilitychange", visit);
    window.addEventListener("pageshow", visit);
    return () => {
      document.removeEventListener("visibilitychange", visit);
      window.removeEventListener("pageshow", visit);
    };
  }, [choice, eligible, path]);
  if (!eligible || dismissed || choice !== "undecided") return null;

  return (
    <aside aria-label="Optional usage data"
      className={`sticky z-30 max-h-[50dvh] overflow-y-auto border-t bg-card shadow-[0_-4px_24px_#18282008] [body:has(input:focus,textarea:focus)_&]:hidden ${research && isAuthenticated ? "bottom-[calc(4.25rem+env(safe-area-inset-bottom))] md:bottom-0" : "bottom-0"}`}>
      <div className="relative mx-auto grid max-w-6xl items-center gap-3 px-4 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))] md:grid-cols-[1fr_auto] md:gap-8 md:pr-16">
        <div>
          <p className="mb-1 pr-9 font-semibold md:pr-0">Can we measure how you use penKeep?</p>
          <Explanation />
        </div>
        <Choices choice={choice} />
        <button type="button" aria-label="Dismiss without allowing usage data" onClick={() => setDismissed(true)}
          className="absolute top-1 right-1 grid size-11 place-items-center text-muted-foreground hover:text-foreground md:top-1/2 md:-translate-y-1/2">
          <X size={18} aria-hidden />
        </button>
      </div>
    </aside>
  );
}

export function UsagePreferences({ settings = false, inline = false }: { settings?: boolean; inline?: boolean }) {
  const choice = useChoice();
  if (choice === "disabled") return inline ? <p role="status">Usage measurement is off in this browser.</p> : null;
  const controls = (
    <div className="max-w-xl space-y-3">
      {!inline && <Explanation />}
      <div className="max-w-64"><Choices choice={choice} /></div>
      <p role="status" className="text-xs text-muted-foreground">
        {choice === "allow" ? "Usage measurement is on." : "Usage measurement is off."} Changes apply immediately in this browser.
      </p>
    </div>
  );
  if (inline) return controls;
  if (settings) return (
    <section className="grid gap-4 border-t py-8 sm:grid-cols-[30%_1fr] sm:gap-8">
      <h2 className="text-lg font-semibold tracking-tight">Usage preferences</h2>
      {controls}
    </section>
  );
  return (
    <details className="mt-2">
      <summary className="w-fit py-2 text-muted-foreground hover:text-primary hover:underline">Usage preferences</summary>
      {controls}
    </details>
  );
}

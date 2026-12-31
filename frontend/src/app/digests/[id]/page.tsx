"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import useSWR, { useSWRConfig } from "swr";
import { toast } from "sonner";
import { api, fetcher } from "@/lib/api";
import { useInvalidateDashboardOverview } from "@/lib/dashboard-overview";
import { AppShell } from "@/components/layout/app-shell";
import { currentDigestActions, digestResearch, digestStatusLabel, savedDigestActions } from "@/lib/digest-status";
import { formatDate } from "@/lib/utils";
import type { DashboardOpenLoop, Digest, Holding, Thesis } from "@/types";

function normalizeDigestTerminology(
  value: string,
  investorProfile: "thesis_driven" | "hearsay_driven" | null,
) {
  if (investorProfile !== "thesis_driven") {
    return value;
  }

  return value
    .replace(/Missing reasons:/g, "Missing theses:")
    .replace(/Stale reasons:/g, "Theses due for refresh:")
    .replace(/Your reason:/g, "Your thesis:")
    .replace(/Threatens this reason/g, "Threatens this thesis")
    .replace(/Review this reason/g, "Review this thesis")
    .replace(/worth a look against your reason\./g, "worth a look against your thesis.")
    .replace(/The reason still holds,/g, "The thesis still holds,")
    .replace(/(\d+) of your reasons need review this week\./g, "$1 of your theses need review this week.");
}

function normalizeDigestText(
  value: string | null | undefined,
  investorProfile: "thesis_driven" | "hearsay_driven" | null,
) {
  if (!value) return "";
  return normalizeDigestTerminology(
    value.replace(/\\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim(),
    investorProfile,
  );
}

function normalizeDigestHtml(
  value: string | null | undefined,
  investorProfile: "thesis_driven" | "hearsay_driven" | null,
) {
  if (!value) return "";
  return normalizeDigestTerminology(value.replace(/\\n/g, "<br />"), investorProfile);
}

export default function DigestDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data: digest, error } = useSWR<Digest>(`/api/digests/${id}`, fetcher);
  const { mutate } = useSWRConfig();
  const invalidateOverview = useInvalidateDashboardOverview();
  const [hiding, setHiding] = useState<string | null>(null);
  const saved = digest ? savedDigestActions(digest) : [];
  const hasWrite = saved.some(action => action.kind === "write");
  const loops = useSWR<DashboardOpenLoop[]>(saved.length ? "/api/dashboard/open-loops" : null, fetcher);
  const holdings = useSWR<Holding[]>(hasWrite ? "/api/portfolio/holdings" : null, fetcher);
  const theses = useSWR<Thesis[]>(hasWrite ? "/api/theses/current" : null, fetcher);

  useEffect(() => {
    if (!digest || digest.reviewed_at) return;
    void api.post(`/api/digests/${digest.id}/review`)
      .then(() => mutate("/api/digests"))
      .catch(() => undefined);
  }, [digest, mutate]);

  async function hideForWeek(key: string) {
    setHiding(key);
    try {
      await api.post("/api/dashboard/open-loops/dismiss", { loop_key: key, dismiss_for_days: 7 });
      void invalidateOverview();
      await loops.mutate(current => current?.filter(loop => loop.loop_key !== key), { revalidate: false });
      toast.success("Follow-up hidden for a week.");
    } catch {
      toast.error("Couldn’t hide this follow-up. Please try again.");
    } finally {
      setHiding(null);
    }
  }

  if (!digest) {
    return (
      <AppShell>
        <div className="mx-auto max-w-3xl space-y-5 px-4 py-8 sm:px-8">
          <Link href="/digests" className="text-sm text-primary underline underline-offset-4">Digest archive</Link>
          <p role="status">{error ? "We couldn’t load this digest." : "Loading your digest…"}</p>
        </div>
      </AppShell>
    );
  }

  if (digest.content.digest_mode === "following") {
    const research = digestResearch(digest.content);
    return <AppShell>
      <div className="mx-auto max-w-3xl space-y-5 px-4 py-6 sm:px-8">
        <Link href="/digests" className="text-sm text-primary underline underline-offset-4">Digest archive</Link>
        <h1 className="type-title text-4xl">{research?.title ?? "Research digest"}</h1>
        <p className="text-sm text-muted-foreground">
          {formatDate(digest.period_end)} · {research && research.summary + " · "}{digestStatusLabel(digest)}
        </p>
        <div className="product-panel break-words p-5 leading-relaxed sm:p-8 [&_a]:underline [&_a]:underline-offset-4 [&_h2]:mb-4 [&_h2]:text-xl"
          dangerouslySetInnerHTML={{ __html: digest.content.html ?? "" }} />
        <div className="flex flex-wrap gap-4 text-sm text-primary underline underline-offset-4">
          <Link href="/research">Open research</Link>
          <Link href={research?.settings ?? "/settings#following-emails"}>Choose email updates</Link>
        </div>
      </div>
    </AppShell>;
  }

  const content = digest.content;
  const profile = content.investor_profile ?? null;
  const actions = currentDigestActions(digest, {
    openLoops: loops.data ?? [], holdings: holdings.data, theses: theses.data,
  });
  const checking = loops.isLoading || holdings.isLoading || theses.isLoading;
  const checkFailed = loops.error || holdings.error || theses.error;
  const archived = saved.filter(item => !actions.some(action => action.action_key === item.action_key));
  const filingCount = content.following_updated_count ?? 0;

  return (
    <AppShell>
      <div className="mx-auto max-w-3xl space-y-7 px-4 py-8 sm:px-8 sm:py-12">
        <Link href="/digests" className="text-sm text-primary underline underline-offset-4">Digest archive</Link>
        <header className="space-y-2">
          <p className="ui-label text-muted-foreground">{digestStatusLabel(digest)} · {formatDate(digest.period_start)} – {formatDate(digest.period_end)}</p>
          <h1 className="type-title text-4xl">Weekly review</h1>
        </header>

        {saved.length > 0 && (
          <section className="product-panel divide-y divide-border" aria-label="Open actions from this digest">
            {checkFailed ? (
              <p className="p-5" role="alert">
                We couldn’t check which actions are still open.{" "}
                <Link href="/dashboard" className="text-primary underline underline-offset-4">Check your portfolio</Link>
              </p>
            ) : checking ? (
              <p role="status" className="p-5">Checking what’s still open…</p>
            ) : actions.length === 0 ? (
              <p className="p-5" role="status">No actions are waiting from this digest.</p>
            ) : actions.map((action, index) => (
              <article key={action.action_key} className="space-y-3 break-words p-5 sm:p-7">
                <p className="ui-label text-primary">
                  {index === 0 ? "Start here" : "Next"} · {action.ticker}
                  {action.carried_forward && " · Carried forward"}
                </p>
                <h2 className={index === 0 ? "type-title text-2xl" : "text-lg font-medium"}>{action.title}</h2>
                <p className="text-sm leading-relaxed text-muted-foreground">{action.detail}</p>
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
                  <Link href={action.cta_href} aria-label={`${action.cta_label} for ${action.ticker}`}
                    className={index === 0
                      ? "inline-flex min-h-11 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
                      : "inline-flex min-h-11 items-center text-sm font-medium text-primary underline underline-offset-4"}>
                    {action.cta_label}
                  </Link>
                  {action.kind === "follow_up" && (
                    <button type="button" disabled={hiding !== null}
                      aria-label={`Hide ${action.ticker} follow-up for a week`}
                      className="min-h-11 text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground disabled:opacity-50"
                      onClick={() => hideForWeek(action.action_key.slice("follow_up:".length))}>
                      {hiding === action.action_key.slice("follow_up:".length) ? "Hiding…" : "Hide for a week"}
                    </button>
                  )}
                </div>
              </article>
            ))}
          </section>
        )}

        <details className="product-panel p-5 sm:p-7" open={saved.length === 0 || filingCount > 0}>
          <summary className="cursor-pointer text-base font-medium">
            Original report · {formatDate(digest.period_end)}
            {filingCount > 0 && ` · ${filingCount} ${filingCount === 1 ? "company" : "companies"} with updates`}
          </summary>
          {content.html?.includes("digest-email-actions") && archived.map(item => (
            <p className="mt-4 text-sm leading-relaxed" key={item.action_key}>
              <strong>{item.ticker}</strong> · {item.title}
            </p>
          ))}
          {content.html ? (
            <div className="digest-body mt-4 break-words leading-relaxed [&_.digest-email-actions]:hidden [&_a]:underline [&_a]:underline-offset-4"
              dangerouslySetInnerHTML={{ __html: normalizeDigestHtml(content.html, profile) }} />
          ) : (
            <div className="mt-4 space-y-3">
              <h2 className="text-lg font-medium">{normalizeDigestText(content.headline || "Report unavailable.", profile)}</h2>
              {content.summary_points?.map((point, i) => <p key={i}>{normalizeDigestText(point, profile)}</p>)}
            </div>
          )}
        </details>
        <Link href="/dashboard" className="inline-block text-sm text-primary underline underline-offset-4">Back to portfolio</Link>
      </div>
    </AppShell>
  );
}

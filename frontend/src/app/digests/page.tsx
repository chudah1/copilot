"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import { api, fetcher } from "@/lib/api";
import { ApiError } from "@/lib/errors";
import { AppShell } from "@/components/layout/app-shell";
import { ideaEmail, useResearchPreferences } from "@/components/research/idea-email";
import { digestResearch, digestStatusLabel, digestStatusTone } from "@/lib/digest-status";
import { formatDate } from "@/lib/utils";
import type { Digest, PortfolioPulse } from "@/types";

function DigestSchedule() {
  const settings = useResearchPreferences();
  const pulse = useSWR<PortfolioPulse>("/api/portfolio/pulse", fetcher);
  const prefs = settings.data;
  if (!prefs || settings.error || settings.isValidating) return null;
  const paused = !prefs.email_enabled || prefs.digest_frequency === "none";
  const ideas = ideaEmail(prefs) === "digest";
  const next = !pulse.error && pulse.data?.next_digest_at;
  const hasSchedule = ideas || prefs.following_digest || !!pulse.data?.pulses?.length;
  const showDate = hasSchedule && next && Number.isFinite(Date.parse(next));
  return <p className="mt-2 max-w-xl text-sm leading-relaxed text-muted-foreground">
    {paused ? "Digest emails are paused." : showDate ? <>
      Next digest check: <time dateTime={next}>{formatDate(next)}</time>.
      {ideas && " We email updates on ideas only when figures change."}
    </> : null}{" "}
    <Link className="text-primary underline underline-offset-4"
      href={paused ? "/settings#digest-schedule" : ideas ? "/settings#idea-emails" : "/settings#following-emails"}>
      Choose email updates
    </Link>
  </p>;
}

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

function digestPreview(
  digest: Digest,
  investorProfile: "thesis_driven" | "hearsay_driven" | null,
) {
  const normalized = normalizeDigestText(digest.content.summary_points?.[0], investorProfile);
  if (!normalized) return "";

  const firstSentence = normalized.split(/(?<=[.!?])\s+/)[0]?.trim() ?? normalized;
  return firstSentence.length <= 150 ? firstSentence : `${firstSentence.slice(0, 147).trimEnd()}...`;
}

function dedupeDigests(digests: Digest[]) {
  const seen = new Set<string>();
  return digests.filter((digest) => {
    const investorProfile = digest.content.investor_profile ?? null;
    const headline = normalizeDigestText(digest.content.headline || "", investorProfile);
    const preview = digestPreview(digest, investorProfile);
    const stats = [
      `${digest.content.events_count ?? 0} events`,
      `${digest.content.holdings_count ?? 0} holdings`,
      `${digest.content.stale_theses_count ?? 0} refresh_due`,
      `${digest.content.missing_theses_count ?? 0} missing`,
    ].join("|");
    const key = [
      formatDate(digest.period_start),
      formatDate(digest.period_end),
      headline,
      preview,
      stats,
      digest.content.following_count || digest.content.idea_count ? digest.content.html : "",
      digest.status.toLowerCase(),
    ].join("|");
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}


export default function DigestsPage() {
  const router = useRouter();
  const [digests, setDigests] = useState<Digest[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    api.get<Digest[]>("/api/digests").then(setDigests).finally(() => setLoading(false));
  }, []);

  const generateNow = async () => {
    setGenerating(true);
    try {
      const digest = await api.post<Digest>("/api/digests/generate");
      setDigests((prev) => [digest, ...prev]);
      toast.success("Digest ready");
      router.push(`/digests/${digest.id}`);
    } catch (error) {
      toast.error(error instanceof ApiError && error.status === 400 ? error.message :
        error instanceof ApiError && error.status === 429 ? "Preview limit reached. Try again in an hour." :
        "We couldn’t prepare your digest. Please try again.");
    } finally {
      setGenerating(false);
    }
  };

  const visibleDigests = dedupeDigests(digests);

  return (
    <AppShell>
      <div className="max-w-5xl mx-auto px-4 sm:px-8 py-10 space-y-6">

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="type-title text-3xl sm:text-4xl">Digest archive</h1>
            <p className="font-sans text-sm text-muted-foreground mt-2 max-w-xl leading-relaxed">
              Preview the last seven days without sending an email.
            </p>
            <DigestSchedule />
          </div>
          <button
            onClick={generateNow}
            disabled={generating}
            className="rounded-md bg-primary px-5 py-3 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50"
          >
            {generating ? "Preparing…" : "Preview digest"}
          </button>
        </div>

        {loading ? (
          <div className="animate-pulse space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="product-panel p-5 flex items-start justify-between gap-6">
                <div className="flex-1 space-y-2.5">
                  <div className="h-2.5 w-40 bg-muted rounded" />
                  <div className="h-4 w-3/4 bg-muted rounded" />
                  <div className="h-3 w-1/2 bg-muted/60 rounded" />
                  <div className="flex gap-4 pt-1">
                    <div className="h-2.5 w-14 bg-muted/50 rounded" />
                    <div className="h-2.5 w-16 bg-muted/50 rounded" />
                  </div>
                </div>
                <div className="shrink-0 space-y-1.5 text-right">
                  <div className="h-2.5 w-10 bg-muted rounded" />
                  <div className="h-2.5 w-16 bg-muted/60 rounded" />
                </div>
              </div>
            ))}
          </div>
        ) : digests.length === 0 ? (
          <div className="product-panel space-y-4 p-6 sm:p-8">
            <h2 className="type-title text-3xl">Your first digest</h2>
            <p className="max-w-xl text-sm leading-relaxed text-muted-foreground">
              Your digest covers ideas and companies you follow, plus any positions you own. Previews are saved here.
            </p>
            <div className="flex flex-wrap gap-4 text-sm text-primary underline underline-offset-4">
              <Link href="/research">Explore ideas and companies</Link>
              <Link href="/connect?return=digests">Import positions</Link>
            </div>
          </div>
        ) : (
          <div className="divide-y divide-border border-y border-border">
            {visibleDigests.map((d) => {
              const research = digestResearch(d.content);
              const preview = digestPreview(d, d.content.investor_profile ?? null);
              return <Link
                key={d.id}
                href={`/digests/${d.id}`}
                className="group flex flex-col justify-between gap-3 py-6 transition-colors sm:flex-row sm:gap-8"
              >
                <div className="flex-1 min-w-0 space-y-2">
                  <p className="text-sm text-muted-foreground">
                    {formatDate(d.period_start)} – {formatDate(d.period_end)}
                  </p>
                  <p className="text-xl font-semibold leading-snug tracking-tight group-hover:text-primary">
                    {normalizeDigestText(d.content.headline || research?.title || "Weekly review", d.content.investor_profile ?? null)}
                  </p>

                  {/* Summary points */}
                  {preview && (
                    <p className="line-clamp-3 whitespace-pre-line text-base leading-relaxed text-muted-foreground">
                      {preview}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-3 pt-1 text-sm text-muted-foreground">
                    {research && <span>{research.summary}</span>}
                    {!!d.content.holdings_count && <span>{d.content.events_count || 0} {d.content.events_count === 1 ? "event" : "events"} · {d.content.holdings_count} {d.content.holdings_count === 1 ? "holding" : "holdings"}</span>}
                    {!!d.content.stale_theses_count && (
                      <>
                        <span className="text-border/60">·</span>
                        <span className="text-xs text-amber-700/80">
                          {d.content.stale_theses_count} refresh due
                        </span>
                      </>
                    )}
                    {!!d.content.missing_theses_count && (
                      <>
                        <span className="text-border/60">·</span>
                        <span className="text-xs text-red-600/80">
                          {d.content.missing_theses_count} missing {d.content.missing_theses_count === 1 ? "thesis" : "theses"}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                <div className="flex shrink-0 items-center justify-between gap-2 text-sm sm:flex-col sm:items-end sm:justify-start">
                  <span className={digestStatusTone(d)}>
                    {digestStatusLabel(d)}{d.sent_at && " " + formatDate(d.sent_at)}
                  </span>
                  <span className="text-primary underline-offset-4 group-hover:underline">Read digest →</span>
                </div>
              </Link>;
            })}
          </div>
        )}
      </div>
    </AppShell>
  );
}

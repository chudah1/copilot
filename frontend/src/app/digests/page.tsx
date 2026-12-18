"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { AppShell } from "@/components/layout/app-shell";
import { digestStatusLabel, digestStatusTone } from "@/lib/digest-status";
import { formatDate } from "@/lib/utils";
import type { Digest } from "@/types";

function digestArchiveCopy(investorProfile: "thesis_driven" | "hearsay_driven" | null) {
  if (investorProfile === "thesis_driven") {
    return {
      title: "Digest archive",
      subtitle: "Your weekly thesis review.",
      fallbackHeadline: "Weekly thesis review",
    };
  }

  if (investorProfile === "hearsay_driven") {
    return {
      title: "Digest archive",
      subtitle: "Your weekly reason review.",
      fallbackHeadline: "Weekly reason review",
    };
  }

  return {
    title: "Digest archive",
    subtitle: "Your weekly review.",
    fallbackHeadline: "Weekly review",
  };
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
      digest.content.following_count ? digest.content.html : "",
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
    } catch (err) {
      toast.error(getErrorMessage(err, "Couldn't generate a digest yet"));
    } finally {
      setGenerating(false);
    }
  };

  const investorProfile = digests[0]?.content.investor_profile ?? null;
  const copy = digestArchiveCopy(investorProfile);
  const visibleDigests = dedupeDigests(digests);
  const latestDigest = visibleDigests[0] ?? null;
  const totalEvents = visibleDigests.reduce((sum, digest) => sum + (digest.content.events_count || 0), 0);
  const hasDigests = visibleDigests.length > 0;
  const followingCount = latestDigest?.content.following_count ?? 0;

  return (
    <AppShell>
      <div className="max-w-5xl mx-auto px-4 sm:px-8 py-10 space-y-6">

        <div className="product-panel overflow-hidden border border-border/70 bg-[linear-gradient(180deg,rgba(163,126,79,0.07),rgba(255,255,255,0.96))] p-5 sm:p-6">
          <div className="flex items-end justify-between gap-4">
            <div className="space-y-2">
            <p className="font-mono text-[10px] uppercase tracking-[0.3em] text-muted-foreground mb-2">
              Archive
            </p>
            <h1 className="font-display italic text-4xl text-foreground leading-tight">
              {copy.title}
            </h1>
            <p className="font-sans text-sm text-muted-foreground mt-2 max-w-xl leading-relaxed">
              {followingCount ? "Filing updates for companies you follow and any positions you own." : copy.subtitle}
            </p>
            </div>
            <button
              onClick={generateNow}
              disabled={generating}
              className="shrink-0 font-mono text-[10px] uppercase tracking-[0.15em] text-primary border border-primary/30 px-4 py-2 hover:bg-primary/5 transition-colors disabled:opacity-50"
            >
              {generating ? "Building…" : "Generate"}
            </button>
          </div>

          {hasDigests && <div className="mt-6 flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted-foreground">
            <span>{visibleDigests.length} in archive</span>
            {!!followingCount && <span>{followingCount} followed in latest digest</span>}
            {!!totalEvents && <span>{totalEvents} portfolio events</span>}
            {latestDigest && <span>Latest: {formatDate(latestDigest.period_end)}</span>}
          </div>}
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
            <h2 className="font-display italic text-3xl">Your first digest</h2>
            <p className="max-w-xl text-sm leading-relaxed text-muted-foreground">
              Follow a company or add a position, then choose Generate to see your first digest here. Generating a digest won’t send an email.
            </p>
            <div className="flex flex-wrap gap-4 text-sm text-primary underline underline-offset-4">
              <Link href="/research">Find a company</Link>
              <Link href="/connect?return=digests">Import positions</Link>
              <Link href="/settings#following-emails">Choose email updates</Link>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {visibleDigests.map((d) => (
              <Link
                key={d.id}
                href={`/digests/${d.id}`}
                className="group product-panel border border-border/60 bg-background/82 p-5 flex items-start justify-between gap-6 transition-colors hover:border-foreground/20"
              >
                <div className="flex-1 min-w-0 space-y-2">
                  {/* Date range */}
                  <div className="flex items-baseline gap-3">
                    <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-muted-foreground">
                      {formatDate(d.period_start)} — {formatDate(d.period_end)}
                    </span>
                    {d.content.digest_mode && (
                      <span className="font-mono text-[9px] uppercase tracking-[0.15em] text-primary/60">
                        {d.content.digest_mode.replace("_", " ")}
                      </span>
                    )}
                  </div>

                  {/* Headline */}
                  <p className="font-display italic text-[1.1rem] text-foreground leading-snug group-hover:text-primary transition-colors">
                    {normalizeDigestText(d.content.headline || copy.fallbackHeadline, d.content.investor_profile ?? null)}
                  </p>

                  {/* Summary points */}
                  {digestPreview(d, d.content.investor_profile ?? null) && (
                    <p className="whitespace-pre-line font-sans italic text-sm text-muted-foreground leading-relaxed line-clamp-3">
                      {digestPreview(d, d.content.investor_profile ?? null)}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-4 pt-1 font-mono text-[10px] text-muted-foreground">
                    {!!d.content.following_count && <span>{d.content.following_count} followed · {d.content.following_updated_count ?? 0} with updates</span>}
                    {!!d.content.holdings_count && <span>{d.content.events_count || 0} events · {d.content.holdings_count} holdings</span>}
                    {!!d.content.stale_theses_count && (
                      <>
                        <span className="text-border/60">·</span>
                        <span className="font-mono text-[10px] text-amber-700/80">
                          {d.content.stale_theses_count} refresh due
                        </span>
                      </>
                    )}
                    {!!d.content.missing_theses_count && (
                      <>
                        <span className="text-border/60">·</span>
                        <span className="font-mono text-[10px] text-red-600/80">
                          {d.content.missing_theses_count} missing {d.content.missing_theses_count === 1 ? "thesis" : "theses"}
                        </span>
                      </>
                    )}
                  </div>
                </div>

                {/* Right: status + date */}
                <div className="shrink-0 text-right space-y-1">
                  <p className={`font-mono text-[11px] uppercase tracking-[0.15em] ${digestStatusTone(d)}`}>
                    ● {digestStatusLabel(d)}
                  </p>
                  {d.sent_at && (
                    <p className="font-mono text-[10px] text-muted-foreground/50">
                      {formatDate(d.sent_at)}
                    </p>
                  )}
                  <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-primary/70">
                    Read digest
                  </p>
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}

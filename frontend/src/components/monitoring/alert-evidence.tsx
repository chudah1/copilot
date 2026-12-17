"use client";

import type { MonitoringEvent } from "@/types";
import { cleanRichText } from "@/lib/text";
import { formatDate } from "@/lib/utils";

export function originalAlertClaim(summary: string | null): string | null {
  const match = summary?.match(/^(?:Your thesis|Your reason|You said):\s*([\s\S]*?)(?=\n(?:We were watching|We watched|What the app was checking|What changed|What happened|Why it matters now|Why this matters now|Next step):|(?![\s\S]))/m);
  return match ? match[1].trim().replace(/^"+|"+$/g, "") : null;
}

function sourceLink(source: string | null) {
  try {
    const url = new URL(source ?? "");
    return ["https:", "http:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

export function AlertEvidence({ event }: { event: MonitoringEvent }) {
  const claim = originalAlertClaim(event.evidence_summary);
  const source = sourceLink(event.source_url);
  return (
    <section className="product-panel space-y-4 border border-primary/25 p-5 sm:p-6" aria-label="Evidence from your alert">
      <div>
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-primary">Evidence from your alert · {formatDate(event.created_at)}</p>
        <h2 className="mt-2 font-display text-[1.6rem] italic leading-tight">{cleanRichText(event.title)}</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          {event.review_action === "not_relevant" || event.review_action === "ignored"
            ? "You marked this evidence as not relevant."
            : event.review_action
              ? "You have already reviewed this evidence."
              : "No decision is required for this item right now. You can still read what prompted the alert."}
        </p>
      </div>
      {claim && <div className="border-l-2 border-primary/25 pl-3">
        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">What you wrote</p>
        <p className="mt-1 whitespace-pre-line text-sm">{cleanRichText(claim)}</p>
      </div>}
      <div>
        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">What the source said</p>
        <p className="mt-1 whitespace-pre-line text-sm leading-relaxed">{cleanRichText(event.summary)}</p>
        {source && <a href={source} target="_blank" rel="noreferrer" className="mt-2 inline-block text-sm text-primary underline underline-offset-2">Read the source ↗</a>}
      </div>
      {event.ai_analysis && <div className="border-t border-border/60 pt-3">
        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-muted-foreground">penKeep&apos;s read at the time</p>
        <p className="mt-1 whitespace-pre-line text-sm leading-relaxed">{cleanRichText(event.ai_analysis)}</p>
      </div>}
    </section>
  );
}

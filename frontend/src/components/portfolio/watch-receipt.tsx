import type { HoldingPulse } from "@/types";

interface Props {
  pulse: HoldingPulse | undefined;
  hasThesis: boolean;
  className?: string;
}

function timeAgo(iso: string): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "just now";
  const diffSec = Math.max(0, Math.floor((Date.now() - then) / 1000));
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  const days = Math.floor(diffSec / 86400);
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  return `${months}mo ago`;
}

export function WatchReceipt({ pulse, hasThesis, className = "" }: Props) {
  const base = "text-xs leading-relaxed";
  const muted = "text-muted-foreground";

  // No thesis → don't offer a fake "checked" reassurance; there's no thesis
  // to check against. The CTA to add one lives elsewhere on the card.
  if (!hasThesis || !pulse) return null;

  if (pulse.coverage_status === "unavailable") {
    return (
      <p className={`${base} ${muted} ${className}`}>
        Latest check unavailable
        {pulse.last_checked_at && ` · Last checked ${timeAgo(pulse.last_checked_at)}`}
      </p>
    );
  }

  // Thesis exists but no pass has run yet — first pulse is in flight.
  if (!pulse.last_checked_at && pulse.coverage_status !== "partial") {
    return (
      <p className={`${base} ${muted} ${className}`}>
        Waiting for the first check
      </p>
    );
  }

  const sources = pulse.sources_count;

  return (
    <p className={`${base} ${muted} ${className}`}>
      <span>{pulse.coverage_status === "partial" ? "Partial check" : "Checked"}{pulse.last_checked_at && ` ${timeAgo(pulse.last_checked_at)}`}</span>
      {typeof sources === "number" && sources > 0 && (
        <>
          <span className="opacity-60 mx-1.5">·</span>
          <span>
            {sources} {sources === 1 ? "source" : "sources"}
          </span>
        </>
      )}
    </p>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { manualCheckResult } from "@/lib/first-evidence-check";
import { formatCurrency } from "@/lib/utils";
import type { CheckNowResponse, MarketSnapshot, PortfolioPulse } from "@/types";

interface CheckNowButtonProps {
  holdingId: string;
  savedAt?: string;
  ticker: string;
  currency?: string;
  portfolioCurrency?: string;
  onComplete: (result: CheckNowResponse) => void | Promise<void>;
}

function cleanTicker(ticker: string): string {
  return ticker.replace(/(?:_US)?_EQ$/i, "").replace(/([A-Z])([a-z]+)$/, "$1");
}

function formatLargeNumber(n: number): string {
  if (n >= 1e12) return `$${(n / 1e12).toFixed(1)}T`;
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(0)}M`;
  return `$${n.toLocaleString()}`;
}

function SnapshotCard({
  snapshot,
  ticker,
  currency,
  portfolioCurrency,
  eventsCreated,
}: {
  snapshot: MarketSnapshot;
  ticker: string;
  currency: string;
  portfolioCurrency: string;
  eventsCreated: number;
}) {
  const pnlPositive = (snapshot.pnl ?? 0) >= 0;
  const priceUp = (snapshot.price_change_pct ?? 0) >= 0;
  const hintsOk = snapshot.watch_hints_ok === snapshot.watch_hints_total && snapshot.watch_hints_total > 0;
  const checkedAt = snapshot.checked_at ? new Date(snapshot.checked_at).getTime() : null;

  const earningsDate = snapshot.upcoming_earnings_date
    ? new Date(snapshot.upcoming_earnings_date).toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    : null;
  const earningsDays = snapshot.upcoming_earnings_date && checkedAt != null
    ? Math.ceil((new Date(snapshot.upcoming_earnings_date).getTime() - checkedAt) / (1000 * 60 * 60 * 24))
    : null;

  return (
    <div className="product-panel mt-4 animate-in fade-in slide-in-from-bottom-2 duration-300 overflow-hidden">
      <div className="border-b border-border/40 px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 shrink-0" />
          <p className="ui-label text-muted-foreground">
            Latest read
          </p>
        </div>
        <p className="mt-1 font-sans text-sm leading-relaxed text-foreground/82">
          {cleanTicker(ticker)} was checked just now.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-0 border-b border-border/40 sm:grid-cols-4 divide-x divide-border/40">
        {snapshot.current_price != null && (
          <div className="px-4 py-3">
            <p className="mb-1 ui-label text-muted-foreground">Price</p>
            <p className="font-mono text-sm font-medium tabular-nums">{formatCurrency(snapshot.current_price, currency)}</p>
            {snapshot.price_change_pct != null && (
              <p className={`text-xs tabular-nums ${priceUp ? "text-emerald-600" : "text-red-600"}`}>
                {priceUp ? "+" : ""}{snapshot.price_change_pct.toFixed(2)}%
              </p>
            )}
          </div>
        )}

        {snapshot.pnl != null && (
          <div className="px-4 py-3">
            <p className="mb-1 ui-label text-muted-foreground">P&L</p>
            <p className={`font-mono text-sm font-medium tabular-nums ${pnlPositive ? "text-emerald-600" : "text-red-600"}`}>
              {formatCurrency(snapshot.pnl, portfolioCurrency)}
            </p>
            {snapshot.pnl_pct != null && (
              <p className={`text-xs tabular-nums ${pnlPositive ? "text-emerald-600" : "text-red-600"}`}>
                {snapshot.pnl_pct >= 0 ? "+" : ""}{snapshot.pnl_pct.toFixed(1)}%
              </p>
            )}
          </div>
        )}

        {snapshot.pe_ratio != null && (
          <div className="px-4 py-3">
            <p className="mb-1 ui-label text-muted-foreground">P/E</p>
            <p className="font-mono text-sm font-medium tabular-nums">{snapshot.pe_ratio.toFixed(1)}</p>
            {snapshot.market_cap != null && (
              <p className="text-xs text-muted-foreground">{formatLargeNumber(snapshot.market_cap)}</p>
            )}
          </div>
        )}

        <div className="px-4 py-3">
          <p className="mb-1 ui-label text-muted-foreground">Watchlist</p>
          {snapshot.watch_hints_total > 0 ? (
            <p className={`font-mono text-sm font-medium tabular-nums ${hintsOk ? "text-emerald-600" : "text-amber-600"}`}>
              {snapshot.watch_hints_ok}/{snapshot.watch_hints_total}
            </p>
          ) : (
            <p className="font-mono text-sm text-muted-foreground">—</p>
          )}
          {snapshot.recent_news_count > 0 ? (
            <p className="text-xs text-muted-foreground">
              {eventsCreated > 0
                ? `${snapshot.recent_news_count} source${snapshot.recent_news_count !== 1 ? "s" : ""} checked · ${eventsCreated} worth review`
                : `${snapshot.recent_news_count} source${snapshot.recent_news_count !== 1 ? "s" : ""} checked · no decision needed`}
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">No fresh evidence sources yet</p>
          )}
        </div>
      </div>

      <div className="px-4 py-3 space-y-2">
        <p className="ui-label text-muted-foreground">
          Evidence read
        </p>
        <p className="font-sans text-sm leading-relaxed text-foreground/80">
          {snapshot.recent_news_count > 0
            ? eventsCreated > 0
              ? `${snapshot.recent_news_count} fresh source${snapshot.recent_news_count !== 1 ? "s were" : " was"} checked and ${eventsCreated} item${eventsCreated !== 1 ? "s" : ""} rose to review.`
              : `${snapshot.recent_news_count} fresh source${snapshot.recent_news_count !== 1 ? "s were" : " was"} checked, but nothing changed the call.`
            : "No fresh evidence sources were checked in this pass."}
        </p>
      </div>

      {earningsDate && earningsDays != null && earningsDays > 0 && earningsDays <= 30 && (
        <div className="border-t border-border/40 px-4 py-2.5">
          <p className="text-xs text-muted-foreground/70">
            Earnings {earningsDate} · {earningsDays} day{earningsDays !== 1 ? "s" : ""} away
          </p>
        </div>
      )}
    </div>
  );
}

// How long we're willing to poll before giving up on a background check-now
// run. Measured worst case on ASML was ~3m40s (transcripts + Gemini + Sonnet
// classification across 37 candidates); the pipeline only makes
// the manual receipt visible after the final commit, so a cap under that leaves
// the button spinning past a run that actually finished. 5 min gives us
// comfortable headroom.
const POLL_INTERVAL_MS = 3000;
const POLL_MAX_MS = 5 * 60 * 1000;

export function CheckNowButton({
  holdingId,
  savedAt,
  ticker,
  currency = "GBP",
  portfolioCurrency = "GBP",
  onComplete,
}: CheckNowButtonProps) {
  const [loading, setLoading] = useState(false);
  const [polling, setPolling] = useState(false);
  const [result, setResult] = useState<CheckNowResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const pendingRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      // Saving a different case remounts this button. A late POST must not
      // start another timer for the check the server will discard.
      pendingRequest.current?.abort();
      if (pollTimer.current) clearInterval(pollTimer.current);
      pollTimer.current = null;
    };
  }, []);

  const stopPolling = () => {
    if (pollTimer.current) {
      clearInterval(pollTimer.current);
      pollTimer.current = null;
    }
    setPolling(false);
    setLoading(false);
  };

  const showResult = async (completed: CheckNowResponse) => {
    stopPolling();
    setResult(completed);
    try {
      await onComplete(completed);
    } catch {
      setError("The check finished, but we couldn’t refresh this position. Reload to see the result.");
    }
  };

  const handleCheckNow = async () => {
    const request = new AbortController();
    pendingRequest.current = request;
    try {
      setLoading(true);
      setResult(null);
      setError(null);
      const requestedAt = Date.now();
      const res = await api.post<CheckNowResponse>(`/api/monitoring/holdings/${holdingId}/check-now`, undefined, {
        signal: request.signal,
      });
      if (request.signal.aborted) return;
      setResult(res);

      // Rate-limited: the server told us to back off, nothing to poll for.
      if (res.status === "rate_limited") {
        setLoading(false);
        return;
      }

      if (res.status !== "running") {
        await showResult(res);
        return;
      }

      // Use server time for both ends of the comparison. A failed attempt
      // also has a receipt, but doesn't advance the last successful check.
      const baselineMs = res.started_at ? Date.parse(res.started_at) : requestedAt;
      // An immediate retry can join a check already running for the old case.
      if (savedAt && res.started_at && baselineMs < Date.parse(savedAt)) {
        stopPolling();
        setError("An earlier check is still running. Try again shortly to check your updated reason.");
        return;
      }
      setPolling(true);
      const startedAt = Date.now();
      const timer = setInterval(async () => {
        if (Date.now() - startedAt > POLL_MAX_MS) {
          stopPolling();
          setError("We couldn’t confirm the result yet. Check back shortly.");
          return;
        }
        try {
          const pulse = await api.get<PortfolioPulse>("/api/portfolio/pulse");
          const holdingPulse = pulse.pulses.find((p) => p.holding_id === holdingId);
          const completed = manualCheckResult(holdingPulse, baselineMs);
          if (completed && pollTimer.current === timer) {
            await showResult(completed);
          }
        } catch (err) {
          // A single poll failure is fine — keep trying until the timeout.
          console.warn("Poll for check-now completion failed:", err);
        }
      }, POLL_INTERVAL_MS);
      pollTimer.current = timer;
    } catch (err) {
      if (request.signal.aborted) return;
      console.error("Check now failed:", err);
      stopPolling();
      setError("We couldn’t start the check. Please try again.");
    }
  };

  const nextAvailable = result?.next_available_at ? new Date(result.next_available_at) : null;
  const isRateLimited = result?.status === "rate_limited";

  return (
    <div>
      <div className="flex items-center gap-4">
        <button
          onClick={handleCheckNow}
          disabled={loading || isRateLimited}
          className="ui-label border border-border text-foreground/70 hover:text-foreground px-4 py-2 transition-colors hover:border-border/80 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {polling ? "Monitoring…" : loading ? "Checking…" : "Check now"}
        </button>

        {isRateLimited && nextAvailable && (
          <span className="text-xs text-muted-foreground/60">
            Next check {nextAvailable.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          </span>
        )}
      </div>

      {error && <p role="alert" className="mt-2 text-xs text-muted-foreground">{error}</p>}
      {result?.status === "completed" && result.snapshot && (
        <SnapshotCard
          snapshot={result.snapshot}
          ticker={ticker}
          currency={currency}
          portfolioCurrency={portfolioCurrency}
          eventsCreated={result.events_created ?? 0}
        />
      )}
    </div>
  );
}

import assert from "node:assert/strict";
import test from "node:test";
import {
  coverageNote, directReading, firstEvidenceCheckStatus, isDirectSignal, latestEvidenceCheck, manualCheckResult, pickFirstEvidence,
} from "../src/lib/first-evidence-check.ts";
import type { MonitoringEvent } from "../src/types/index.ts";
import { evidenceLabel } from "../src/lib/evidence-label.ts";

const pass = {
  triggered_by: "check_now",
  finished_at: "2026-12-16T12:00:00Z",
  payload: { sources: { edgar: { queried: true } } },
};

test("a quiet finished pass is distinct from waiting and failure", () => {
  assert.equal(firstEvidenceCheckStatus(null, false), "checking");
  assert.equal(firstEvidenceCheckStatus(null, true), "unavailable");
  assert.equal(firstEvidenceCheckStatus(pass, false), "complete");
  assert.equal(firstEvidenceCheckStatus({ ...pass, payload: { error: "Market data unavailable" } }, false), "unavailable");
});

test("a finished pass with a provider error reports partial coverage", () => {
  assert.equal(firstEvidenceCheckStatus({
    ...pass,
    payload: { sources: { ...pass.payload.sources, news: { queried: true, error: "Unavailable" } } },
  }, false), "partial");
});

test("an oil signal needs its own dated observation, even with a successful backup news search", () => {
  const receipt = {
    ...pass,
    payload: { sources: {
      gemini_news: { queried: true, error: "private provider diagnostic" },
      fallback_news: { queried: true, details: { status: "ok", include_company: true } },
      macro_data: { queried: true, details: { status: "partial", signals: {
        wti: { status: "checked" as const, as_of: "2026-12-15", value: 65.3, unit: "USD/barrel" },
        yield: { status: "checked" as const, as_of: "2026-12-15", value: 0, unit: "%" },
        other: { status: "unsupported" as const },
        brent: { status: "unavailable" as const },
      } } },
    } },
  };
  assert.equal(directReading(receipt, "wti"), "$65.30 per barrel · 15 Dec 2026");
  assert.equal(directReading(receipt, "yield"), "0.00% · 15 Dec 2026");
  assert.equal(directReading(receipt, "other"), "No direct data source for this check.");
  assert.equal(directReading(receipt, "brent"), "No reading available in the last check.");
  assert.equal(directReading(receipt, "new-id"), "No reading recorded yet.");
  assert.equal(evidenceLabel("macro_series_change"), "Economic indicator");
  assert.match(coverageNote(receipt), /backup news source/);
  assert.match(coverageNote(receipt), /direct readings/);
  assert.doesNotMatch(coverageNote(receipt), /private provider diagnostic/);
  assert.equal(firstEvidenceCheckStatus(receipt, false), "partial");
});

test("a missing primary key can still use a backup source", () => {
  const sources = {
    gemini_news: { queried: false, details: { status: "not_configured" } },
    fallback_news: { queried: true, details: { include_company: true, status: "ok" } },
  };
  const receipt = { ...pass, payload: { sources } };
  assert.equal(coverageNote(receipt), "We used a backup news source.");
  assert.equal(firstEvidenceCheckStatus(receipt, false), "complete");
});

test("a confirmed market fallback is visible without disclosing the provider error", () => {
  const market = { queried: true, details: { status: "partial", missing: ["alpha_vantage"] }, error: "private" };
  const receipt = { ...pass, payload: { sources: { qualitative_market_data: market } } };
  assert.equal(coverageNote(receipt), "We used a backup source for market data.");
  market.details.missing = ["income_statement"];
  assert.equal(coverageNote(receipt), "");
});

test("only external price moves and macro signals qualify for a direct reading", () => {
  assert.equal(isDirectSignal("price_move", "held_company"), false);
  assert.equal(isDirectSignal("price_move", "commodity"), true);
  assert.equal(isDirectSignal("price_move", "macro_series"), true);
  assert.equal(isDirectSignal("price_move", "benchmark"), true);
  assert.equal(isDirectSignal("macro_series_change", null), true);
  assert.equal(isDirectSignal("news_topic", "commodity"), false);
});

test("core PCE uses its reference month and names the year-over-year comparison", () => {
  const pce = { status: "checked" as const, series_id: "PCEPILFE", as_of: "2026-10-01", value: 2.8, unit: "%" };
  const sources = { macro_data: { queried: true, details: { signals: { pce } } } };
  assert.equal(directReading({ ...pass, payload: { sources } }, "pce"), "2.80% YoY · Oct 2026");
});

test("successful driver queries cannot hide a failed company news lookup", () => {
  const sources = {
    gemini_news: { queried: true, error: "failed" },
    fallback_news: { queried: true, details: { include_company: true, status: "partial", failed_queries: ["company"] } },
  };
  assert.equal(coverageNote({ ...pass, payload: { sources } }), "We couldn’t check company news.");
});

test("name an unavailable indicator once even when two claims use it", () => {
  const missed = { status: "unavailable" as const, label: "WTI crude oil" };
  const macro_data = { queried: true, details: {
    status: "partial",
    signals: { first: missed, second: missed, other: { status: "checked" as const, label: "US real yield" } },
  } };
  const receipt = { ...pass, payload: { sources: { macro_data } } };
  assert.equal(coverageNote(receipt), "No reading available for WTI crude oil.");
});

test("a failed or partial news search is not a successful fallback", () => {
  const failure = { queried: true, error: "billing failure" };
  const newsPass = (fallback_news: { queried: boolean; details: { status: string; include_company: boolean } }) =>
    ({ ...pass, payload: { sources: { gemini_news: failure, fallback_news } } });
  assert.match(coverageNote(newsPass({ queried: true, details: { status: "unavailable", include_company: true } })), /couldn’t check company news/);
  assert.match(coverageNote(newsPass({ queried: true, details: { status: "partial", include_company: true } })), /only check some news sources/);
  assert.match(coverageNote(newsPass({ queried: true, details: { status: "ok", include_company: false } })), /couldn’t check company news/);
  assert.equal(coverageNote(pass), "");
  assert.equal(coverageNote(null), "");
});

test("a partial source without an error message still prevents an all-clear", () => {
  const mixed = { sources: { ...pass.payload.sources, macro_data: { queried: true, details: { status: "partial" } } } };
  assert.equal(firstEvidenceCheckStatus({ ...pass, payload: mixed }, false), "partial");
});

test("a pass begun before a rewrite cannot count as a check of the new reason", () => {
  const changed = "2026-12-16T11:45:00Z";
  const inFlight = { ...pass, started_at: "2026-12-16T11:44:00Z", thesis_id: "active" };
  const replaced = { ...pass, started_at: changed, thesis_id: "old" };
  assert.equal(latestEvidenceCheck([inFlight, replaced], "active", changed), null);
  const fresh = { ...pass, started_at: changed, thesis_id: "active" };
  assert.equal(latestEvidenceCheck([inFlight, replaced, fresh], "active", changed), fresh);
});

test("first check uses a finished live pass, not an SEC poll or the lookback", () => {
  const limited = { ...pass, payload: { status: "partial" as const } };
  const live = latestEvidenceCheck([
    { ...pass, triggered_by: "edgar_watch" },
    { ...pass, triggered_by: "historical_audit" },
    { ...pass, finished_at: null },
    limited,
    pass,
  ]);
  assert.equal(live, limited);
  assert.equal(firstEvidenceCheckStatus(live, false), "partial");
  assert.equal(firstEvidenceCheckStatus({ ...pass, payload: { status: "unavailable" } }, false), "unavailable");
});

test("first-pulse and post-earnings receipts count as live checks but never complete manual polling", () => {
  const since = "2026-12-16T11:59:00Z";
  for (const triggered_by of ["first_pulse", "post_earnings"]) {
    const receipt = { ...pass, triggered_by, started_at: since, thesis_id: "current" };
    assert.equal(latestEvidenceCheck([receipt, pass], "current", since), receipt);
    assert.equal(latestEvidenceCheck([{ ...receipt, finished_at: null }], "current", since), null);
    assert.equal(latestEvidenceCheck([receipt], "replacement", since), null);
    assert.equal(latestEvidenceCheck([receipt], "current", pass.finished_at), null);
    const pulse = { last_checked_at: receipt.finished_at, last_check_now_at: null };
    assert.equal(manualCheckResult(pulse, Date.parse(since)), null);
  }
});

test("only a new manual receipt ends polling, including failures and real findings", () => {
  const since = Date.parse("2026-12-16T12:00:00Z");
  const pulse = {
    last_checked_at: "2026-12-16T12:04:00Z",
    last_check_now_at: "2026-12-16T11:55:00Z",
    last_check_now_status: "complete" as const,
    last_check_now_events: 3,
  };
  assert.equal(manualCheckResult(undefined, since), null);
  assert.equal(manualCheckResult(pulse, since), null);
  const fresh = { ...pulse, last_check_now_at: "2026-12-16T12:00:03Z" };
  assert.equal(manualCheckResult(fresh, since)?.events_created, 3);
  assert.equal(manualCheckResult({ ...fresh, last_check_now_status: "partial" }, since)?.status, "partial");
  const failed = manualCheckResult({ ...fresh, last_check_now_status: "unavailable", last_check_now_events: 0 }, since);
  assert.equal(failed?.status, "unavailable");
});

test("the first finding comes from the saved reason and prioritizes a relevant source", () => {
  const finding = (id: string, overrides: Partial<MonitoringEvent> = {}) => ({
    id, thesis_id: "new", review_action: null, verdict: "supports",
    source_url: "https://example.com/filing", created_at: pass.finished_at, ...overrides,
  } as MonitoringEvent);

  const evidence = [
    finding("old", { thesis_id: "previous", verdict: "threatens" }),
    finding("dismissed", { review_action: "not_relevant", verdict: "threatens" }),
    finding("background", { verdict: "neutral" }),
    finding("support"),
    finding("challenge-without-source", { verdict: "threatens", source_url: "javascript:void(0)" }),
    finding("challenge", { verdict: "threatens" }),
  ];
  assert.equal(pickFirstEvidence(evidence, "new")?.id, "challenge");
  assert.equal(pickFirstEvidence(evidence, "missing"), null);
});

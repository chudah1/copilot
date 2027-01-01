"use client";

import { useRef, useState } from "react";
import useSWR from "swr";
import { toast } from "sonner";

import { api, fetcher } from "@/lib/api";
import { DecisionPrompt, useDecisionPrompt } from "@/components/dashboard/decision-prompt";
import { CalculationDetails } from "@/components/monitoring/calculation-receipt";
import { priorClaimTitle, priorClaimOutcome } from "@/lib/decision-journal";
import { Textarea } from "@/components/ui/textarea";
import { InfoTip } from "@/components/ui/info-tip";
import { formatDate } from "@/lib/utils";
import { evidenceLabel } from "@/lib/evidence-label";
import { cleanRichText } from "@/lib/text";
import type {
  ClaimCheckInState,
  ClaimEvidenceItem,
  SubmitClaimReviewsResponse,
  ThesisCheckIn as ThesisCheckInData,
} from "@/types";

type ClaimStatus = "holds" | "weakened" | "broken";
type ThesisAction = "keep_lowered" | "rewrite" | "invalidate";

interface Props {
  thesisId: string;
  ticker: string;
  investorProfile: "thesis_driven" | "hearsay_driven" | null;
  writtenCase: {
    whyOwnIt: string;
    stillTrueIf: string | null;
    breaksIf: string | null;
  };
  onFlagEvent: (eventId: string) => Promise<void>;
  onAfterSubmit: (result: SubmitClaimReviewsResponse, thesisAction: ThesisAction | null) => Promise<void> | void;
  presentation?: "standard" | "guided";
  focusEventId?: string | null;
  focusOriginalClaim?: string | null;
}

const STATUS_CHIP: Record<ClaimStatus, string> = {
  holds: "border-emerald-500/25 bg-emerald-500/8 text-emerald-700",
  weakened: "border-amber-500/25 bg-amber-500/8 text-amber-700",
  broken: "border-red-500/25 bg-red-500/8 text-red-700",
};

const CASE_SECTION_LABEL: Record<NonNullable<ClaimCheckInState["case_section"]>, string> = {
  why_own_it: "Why I own it",
  must_remain_true: "Still true if",
  what_would_change_my_mind: "Breaks if",
};

function claimKey(claim: ClaimCheckInState): string {
  // Revalidate the answer when new evidence arrives or a warning is removed.
  return [claim.claim_id ?? "general", ...claim.threatens.map(item => item.id).sort()].join(":");
}

const VERDICTS: Record<ClaimStatus, string> = {
  holds: "Still holds",
  weakened: "Less certain",
  broken: "No longer holds",
};

function writtenCaseLabel(investorProfile: "thesis_driven" | "hearsay_driven" | null) {
  if (investorProfile === "hearsay_driven") {
    return {
      heading: "Your reason",
      fallback: "Your core reason",
    };
  }
  if (investorProfile === "thesis_driven") {
    return {
      heading: "Your thesis",
      fallback: "Your core thesis",
    };
  }
  return {
    heading: "Your reason",
    fallback: "Your core reason",
  };
}

function EvidenceRow({
  item,
  onFlag,
  flagging,
  removalLabel,
  prompt,
  focused = false,
  originalClaim = null,
}: {
  item: ClaimEvidenceItem;
  onFlag: (eventId: string) => Promise<void>;
  flagging: boolean;
  removalLabel: string;
  prompt?: string | null;
  focused?: boolean;
  originalClaim?: string | null;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <div className={`border-t py-3 ${focused ? "border-primary/60" : "border-border/70"}`}>
      {focused && <p className="mb-2 ui-label text-primary">Evidence from your alert</p>}
      {focused && originalClaim && <div className="mb-3 border-l-2 border-primary/25 pl-3">
        <p className="ui-label text-muted-foreground">What you wrote when this was checked</p>
        <p className="mt-1 whitespace-pre-line text-sm">{cleanRichText(originalClaim)}</p>
      </div>}
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
        <span className="font-medium">{evidenceLabel(item.event_type)}</span>
        <span>{formatDate(item.created_at)}</span>
      </div>
      <p className="mt-1.5 max-w-2xl whitespace-pre-line text-sm leading-relaxed">
        {cleanRichText(item.summary || item.title)}
      </p>
      <CalculationDetails event={item} />
      {item.ai_analysis && cleanRichText(item.ai_analysis) !== cleanRichText(item.summary || item.title) && (
        <details className="mt-1 text-sm">
          <summary className="py-2 font-medium text-primary">Why penKeep flagged this</summary>
          <p className="mt-1 max-w-2xl whitespace-pre-line leading-relaxed text-muted-foreground">{cleanRichText(item.ai_analysis)}</p>
        </details>
      )}
      <div className="flex flex-wrap items-center justify-between gap-x-4 text-[13px]">
        {item.source_url && /^https?:\/\//i.test(item.source_url) && (
          <a href={item.source_url} target="_blank" rel="noreferrer"
            className="inline-flex min-h-10 items-center font-medium text-primary underline underline-offset-4">
            Read source ↗
          </a>
        )}
        {(!confirming || !prompt) && <button type="button" disabled={flagging} onClick={() => prompt ? setConfirming(true) : void onFlag(item.id)}
          className="min-h-10 text-muted-foreground underline underline-offset-4 hover:text-foreground disabled:opacity-40">
          {flagging ? "Removing…" : removalLabel}
        </button>}
      </div>
      {confirming && prompt && <div className="mt-1 border-l-2 border-primary/35 pl-3 text-sm">
        <p role="status" className="max-w-xl leading-relaxed">{prompt}</p>
        <div className="mt-1 flex flex-wrap items-center gap-x-4">
          <button type="button" disabled={flagging} onClick={() => setConfirming(false)}
            className="min-h-11 font-medium text-primary">Keep for review</button>
          <button type="button" disabled={flagging} onClick={() => void onFlag(item.id)}
            className="min-h-11 text-muted-foreground underline underline-offset-4 disabled:opacity-40">
            {flagging ? "Removing…" : removalLabel}
          </button>
        </div>
      </div>}
    </div>
  );
}

export function ThesisCheckIn({
  thesisId,
  ticker,
  investorProfile,
  writtenCase,
  onFlagEvent,
  onAfterSubmit,
  presentation = "standard",
  focusEventId = null,
  focusOriginalClaim = null,
}: Props) {
  const { data, mutate, isLoading, error } = useSWR<ThesisCheckInData>(`/api/theses/${thesisId}/check-in`, fetcher);
  const dismissPrompt = useDecisionPrompt("dismiss", Boolean(data?.claims.some(claim => claim.claim_id && claim.needs_review)));
  const [decisions, setDecisions] = useState<Record<string, ClaimStatus>>({});
  const [notes, setNotes] = useState("");
  const [thesisAction, setThesisAction] = useState<ThesisAction | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [flaggingId, setFlaggingId] = useState<string | null>(null);
  const [requestedStep, setGuidedStep] = useState<"brief" | "evidence" | "decision">(focusEventId ? "evidence" : "brief");

  const stepsRef = useRef<HTMLDivElement>(null);
  const moveTo = (step: typeof requestedStep) => {
    setGuidedStep(step);
    requestAnimationFrame(() => {
      stepsRef.current?.querySelector<HTMLButtonElement>('[aria-current="step"]')?.focus({ preventScroll: true });
      stepsRef.current?.scrollIntoView({ block: "start" });
    });
  };

  if (error && !data) {
    return <p role="alert" className="product-panel p-5 text-sm">
      Couldn’t load the evidence. <button onClick={() => void mutate()} className="font-medium text-primary underline">Try again</button>
    </p>;
  }

  if (isLoading || !data) {
    return (
      <div className="product-panel p-5 sm:p-6">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-amber-400" />
          Loading the evidence…
        </div>
      </div>
    );
  }

  // What changed should only show parts of the case that have new evidence or
  // need a decision. Empty claims belong on the Original case tab.
  const claims = data.claims.filter(
    (claim) =>
      claim.needs_review ||
      claim.supports.length + claim.threatens.length + claim.neutral.length > 0,
  ).map((claim) => focusEventId ? {
    ...claim,
    threatens: [...claim.threatens].sort((a, b) => Number(b.id === focusEventId) - Number(a.id === focusEventId)),
  } : claim).sort((a, b) => Number(b.threatens.some((item) => item.id === focusEventId)) - Number(a.threatens.some((item) => item.id === focusEventId))
    || Number(b.needs_review) - Number(a.needs_review));
  const hasEvidence = claims.some(
    (claim) => claim.supports.length + claim.threatens.length + claim.neutral.length > 0,
  );
  const pendingClaims = claims.filter((claim) => claim.needs_review);
  const undecided = pendingClaims.filter((claim) => !decisions[claimKey(claim)]);
  const answers = pendingClaims.filter(claim => decisions[claimKey(claim)]);
  const anyBroken = answers.some(claim => decisions[claimKey(claim)] === "broken");
  const lowersConfidence = anyBroken ? thesisAction === "keep_lowered" : answers.some(claim => decisions[claimKey(claim)] === "weakened");
  const guidedStep = requestedStep === "decision" && undecided.length ? "evidence" : requestedStep;
  const writtenCaseCopy = writtenCaseLabel(investorProfile);
  const subjectWord = investorProfile === "thesis_driven" ? "thesis" : "reason";
  const possessiveSubject = `your ${subjectWord}`;
  const removalLabel = "Mark as not relevant";
  const canSubmit =
    answers.length > 0 &&
    undecided.length === 0 &&
    (!anyBroken || thesisAction !== null) &&
    !submitting && flaggingId == null;

  const handleFlag = async (eventId: string) => {
    if (flaggingId || submittingRef.current) return;
    try {
      setFlaggingId(eventId);
      await onFlagEvent(eventId);
      setThesisAction(null);
      await mutate();
    } finally {
      setFlaggingId(null);
    }
  };

  const handleSubmit = async () => {
    if (!canSubmit || submittingRef.current) return;
    try {
      submittingRef.current = true;
      setSubmitting(true);
      const result = await api.post<SubmitClaimReviewsResponse>(`/api/theses/${thesisId}/claim-reviews`, {
        decisions: answers.map(claim => ({
          claim_id: claim.claim_id,
          evidence_ids: claim.threatens.map(item => item.id),
          status: decisions[claimKey(claim)],
        })),
        thesis_action: anyBroken ? thesisAction : null,
        notes: notes.trim() ? notes.trim() : null,
      });
      toast.success("Decision saved.");
      setDecisions({});
      setNotes("");
      setThesisAction(null);
      setGuidedStep("brief");
      try {
        await mutate();
        await onAfterSubmit(result, anyBroken ? thesisAction : null);
      } catch (refreshError) {
        console.error("Decision saved but follow-up refresh failed", refreshError);
        toast.warning("Decision saved. Refresh the page to see the latest status.");
      }
    } catch (error) {
      console.error(error);
      toast.error(error instanceof Error && error.message.startsWith("The evidence changed or was already reviewed.")
        ? "The evidence changed or was already reviewed. Check the latest updates."
        : "Couldn’t save your decision. Please try again.");
      void mutate();
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const guided = presentation === "guided";
  const guidedReviewActive = guided && pendingClaims.length > 0;
  const firstClaim = pendingClaims[0];
  const headline = firstClaim?.threatens[0] ?? firstClaim?.neutral[0] ?? firstClaim?.supports[0];

  return (
    <div className="space-y-4">
      {guidedReviewActive && (
        <div ref={stepsRef} role="group" aria-label="Review steps" className="grid scroll-mt-36 grid-cols-3 gap-2">
          {(
            [
              { id: "brief", number: "1", label: "Overview" },
              { id: "evidence", number: "2", label: "Evidence" },
              { id: "decision", number: "3", label: "Decision" },
            ] as const
          ).map((step) => {
            const active = guidedStep === step.id;
            const unavailable =
              step.id === "decision" &&
              (undecided.length > 0 || answers.length === 0);
            return (
              <button
                key={step.id}
                type="button"
                onClick={() => moveTo(step.id)}
                disabled={unavailable}
                aria-current={active ? "step" : undefined}
                className={`flex min-h-11 items-center justify-center gap-1.5 border-b-2 text-[13px] font-medium disabled:cursor-not-allowed disabled:text-muted-foreground/65 sm:justify-start sm:text-sm ${active ? "border-primary text-primary" : "border-border text-muted-foreground enabled:hover:text-primary"}`}
              >
                <span className="hidden sm:inline">{step.number}.</span>
                {step.label}
              </button>
            );
          })}
        </div>
      )}

      {guidedReviewActive && guidedStep === "brief" && (
        <section className="py-2 sm:py-4">
          <h2 className="type-title max-w-2xl text-2xl leading-tight sm:text-3xl">
            What changed for {ticker}?
          </h2>
          {firstClaim?.claim_id && (
            <blockquote className="mt-5 border-l-2 border-primary/45 pl-4">
              <p className="ui-label text-muted-foreground">{firstClaim.case_section ? CASE_SECTION_LABEL[firstClaim.case_section] : "What you wrote"}</p>
              <p className="mt-1 max-w-2xl text-base leading-relaxed">{cleanRichText(firstClaim.label)}</p>
            </blockquote>
          )}
          {headline && <p className="mt-5 text-[13px] font-medium text-muted-foreground">{evidenceLabel(headline.event_type)} · {formatDate(headline.created_at)}</p>}
          <p className="mt-1.5 line-clamp-4 max-w-2xl text-sm leading-relaxed">
            {cleanRichText(headline?.summary || headline?.title || firstClaim.needs_review_reason || `Check whether the new evidence changes ${possessiveSubject}.`)}
          </p>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button type="button" onClick={() => moveTo("evidence")}
              className="min-h-11 rounded-md bg-primary px-5 text-sm font-medium text-white hover:bg-primary/90">
              Review evidence →
            </button>
            {pendingClaims.length > 1 && <span className="text-sm text-muted-foreground">{pendingClaims.length} assumptions to review</span>}
          </div>
        </section>
      )}

      {(!guidedReviewActive || guidedStep === "brief") && (
        <div className="space-y-3">
          {!guidedReviewActive && (
            <div>
              <p className="mb-1 ui-label text-muted-foreground">
                {pendingClaims.length > 0 ? "Decision needed" : "Evidence reviewed"}
              </p>
              <p className="type-title text-[1.6rem] leading-tight text-foreground">
                {pendingClaims.length > 0
                  ? `Does this change ${possessiveSubject} for ${ticker}?`
                  : hasEvidence
                    ? "No decision needed."
                    : `Nothing is testing ${possessiveSubject} right now.`}
              </p>
              <p className="mt-2 max-w-2xl font-sans text-sm leading-relaxed text-foreground/75">
                {pendingClaims.length > 0
                  ? `Read the evidence, then say whether the part of ${possessiveSubject} below still holds.`
                  : `PenKeep checked the new evidence. It does not currently test ${possessiveSubject} strongly enough to need a decision.`}
              </p>
            </div>
          )}

        <details key={guidedReviewActive ? "guided" : "standard"} open={!guidedReviewActive} className="border-t py-2">
          <summary className="py-3 text-sm font-medium text-primary">{guidedReviewActive ? `Read ${possessiveSubject} in full` : writtenCaseCopy.heading}</summary>
          <div className="mt-3 grid gap-4 lg:grid-cols-3">
            <div>
              <p className="ui-label text-muted-foreground/80">Why I own it</p>
              <p className="mt-1.5 font-sans text-sm leading-relaxed text-foreground/85">{writtenCase.whyOwnIt}</p>
            </div>
            {writtenCase.stillTrueIf && (
              <div>
                <p className="ui-label text-muted-foreground/80">Still true if</p>
                <p className="mt-1.5 font-sans text-sm leading-relaxed text-foreground/85">{writtenCase.stillTrueIf}</p>
              </div>
            )}
            {writtenCase.breaksIf && (
              <div>
                <p className="ui-label text-muted-foreground/80">Breaks if</p>
                <p className="mt-1.5 font-sans text-sm leading-relaxed text-foreground/85">{writtenCase.breaksIf}</p>
              </div>
            )}
          </div>
        </details>
        </div>
      )}

      {(!guidedReviewActive || guidedStep === "evidence") && (
        <div className="space-y-3">
        {(pendingClaims.length ? pendingClaims : claims).map((claim) => {
          const key = claimKey(claim);
          const decision = decisions[key];
          const evidenceCount = claim.threatens.length + claim.supports.length + claim.neutral.length;
          return (
            <div
              key={key}
              className={`product-panel p-4 sm:p-5 ${claim.needs_review ? "border-amber-500/30" : ""}`}
            >
              {(claim.needs_review || claim.last_reviewed_at) && <div className="flex flex-wrap items-center gap-2">
                {claim.needs_review && <span className="inline-flex items-center border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 ui-label text-amber-700">
                  Needs your decision
                </span>}
                {claim.last_reviewed_at && !claim.needs_review && (
                  <span className="text-xs text-muted-foreground/70">
                    Reviewed {formatDate(claim.last_reviewed_at)}
                  </span>
                )}
              </div>}
              {claim.case_section && (
                <p className="mt-2 ui-label text-primary/70">
                  Tests · {CASE_SECTION_LABEL[claim.case_section]}
                </p>
              )}
              <p className="mt-2 font-sans text-sm leading-relaxed text-foreground">
                {claim.claim_id ? `“${claim.label}”` : writtenCaseCopy.fallback}
              </p>
              {claim.needs_review && claim.prior_decision && (
                <div className="mt-3 max-w-2xl space-y-1 border-l-2 border-primary/35 pl-3 text-sm leading-relaxed">
                  <p>{formatDate(claim.prior_decision.decided_at)} · {priorClaimTitle(claim.prior_decision)}</p>
                  <p className="text-muted-foreground">
                    {claim.prior_decision.resolved_at && <>Checked {formatDate(claim.prior_decision.resolved_at)} · </>}
                    {priorClaimOutcome(claim.prior_decision)}
                  </p>
                </div>
              )}

              {evidenceCount > 0 && (
                <div className="mt-3 space-y-2">
                  {claim.threatens.length > 0 && (
                    <div className="space-y-2">
                      <div className="flex items-center gap-1.5">
                        <p className="ui-label text-muted-foreground/80">
                          {claim.needs_review ? "Against" : "Early pressure"} · {claim.threatens.length}
                        </p>
                        <InfoTip label={claim.needs_review ? "Against" : "Early pressure"}>
                          {`Evidence that weakens this part of ${possessiveSubject}. It only asks for a decision when the pressure is strong enough.`}
                        </InfoTip>
                      </div>
                      {claim.threatens.slice(0, 2).map((item) => (
                        <EvidenceRow key={item.id} item={item} onFlag={handleFlag} flagging={flaggingId === item.id} removalLabel={removalLabel} focused={item.id === focusEventId} originalClaim={focusOriginalClaim} prompt={claim.claim_id && claim.needs_review ? dismissPrompt : null} />
                      ))}
                      {claim.threatens.length > 2 && (
                        <details className="group border border-border/60 bg-background/45 px-3 py-2">
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-3">
                            <span className="font-sans text-xs text-foreground/70">
                              {claim.threatens.length - 2} more challenging update{claim.threatens.length - 2 === 1 ? "" : "s"}
                            </span>
                            <span className="ui-label text-muted-foreground group-open:hidden">Show</span>
                            <span className="hidden ui-label text-muted-foreground group-open:inline">Hide</span>
                          </summary>
                          <div className="mt-2 space-y-2">
                            {claim.threatens.slice(2).map((item) => (
                              <EvidenceRow key={item.id} item={item} onFlag={handleFlag} flagging={flaggingId === item.id} removalLabel={removalLabel} prompt={claim.claim_id && claim.needs_review ? dismissPrompt : null} />
                            ))}
                          </div>
                        </details>
                      )}
                    </div>
                  )}
                  {claim.supports.length > 0 && (
                    <details className="group border-t border-border/50 pt-2">
                      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 py-1">
                        <span className="flex items-center gap-1.5">
                          <span className="ui-label text-emerald-700/80">
                            Held up · {claim.supports.length}
                          </span>
                        <InfoTip label="Held up">
                          {`Evidence that supports this part of ${possessiveSubject}. It stays in the trail but does not require a response.`}
                        </InfoTip>
                        </span>
                        <span className="ui-label text-muted-foreground group-open:hidden">Show</span>
                        <span className="hidden ui-label text-muted-foreground group-open:inline">Hide</span>
                      </summary>
                      <div className="mt-2 space-y-2">
                        {claim.supports.map((item) => (
                          <EvidenceRow key={item.id} item={item} onFlag={handleFlag} flagging={flaggingId === item.id} removalLabel={removalLabel} />
                        ))}
                      </div>
                    </details>
                  )}
                  {claim.neutral.length > 0 && (
                    <details className="group border-t border-border/50 pt-2">
                      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 py-1">
                        <span className="flex items-center gap-1.5">
                          <span className="ui-label text-muted-foreground/80">
                            Background · {claim.neutral.length}
                          </span>
                        <InfoTip label="Background">
                          {`Related evidence that neither supports nor weakens this part of ${possessiveSubject}. It is kept for context and needs no response.`}
                        </InfoTip>
                        </span>
                        <span className="ui-label text-muted-foreground group-open:hidden">Show</span>
                        <span className="hidden ui-label text-muted-foreground group-open:inline">Hide</span>
                      </summary>
                      <div className="mt-2 space-y-2">
                        {claim.neutral.map((item) => (
                          <EvidenceRow key={item.id} item={item} onFlag={handleFlag} flagging={flaggingId === item.id} removalLabel={removalLabel} />
                        ))}
                      </div>
                    </details>
                  )}
                </div>
              )}

              {claim.needs_review ? (
                <div className="mt-4 space-y-2">
                  <p className="font-sans text-xs font-medium text-foreground/80">Does this part of {possessiveSubject} still hold?</p>
                  <div className="grid gap-2 sm:grid-cols-3">
                    {(
                      [
                        { status: "holds", label: "Yes, it still holds" },
                        { status: "weakened", label: data.thesis_confidence === "low" ? "It looks weaker" : "Lower my confidence" },
                        { status: "broken", label: "No, this breaks it" },
                      ] as const
                    ).map((option) => (
                      <button
                        key={option.status}
                        type="button"
                        onClick={() => {
                          setThesisAction(null);
                          setDecisions((current) => {
                            if (current[key] === option.status) {
                              const next = { ...current };
                              delete next[key];
                              return next;
                            }
                            return { ...current, [key]: option.status };
                          });
                        }}
                        aria-pressed={decision === option.status}
                        className={`min-h-11 rounded-md border px-3 py-2.5 text-left font-sans text-sm transition-colors ${
                          decision === option.status
                            ? STATUS_CHIP[option.status]
                            : "border-border/70 bg-background/70 text-foreground/80 hover:bg-background"
                        }`}
                      >
                        {option.label}
                      </button>
                    ))}
                  </div>
                </div>
              ) : evidenceCount > 0 ? (
                <p className="mt-3 font-sans text-xs text-muted-foreground">No response needed.</p>
              ) : null}
            </div>
          );
        })}
        {guidedReviewActive && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-4">
            <button
              type="button"
              onClick={() => moveTo("brief")}
              className="ui-label text-muted-foreground transition-colors hover:text-foreground"
            >
              ← Back
            </button>
            <div className="flex flex-wrap items-center gap-3">
              {undecided.length > 0 && (
                <p className="font-sans text-xs text-muted-foreground">
                  {undecided.length} part{undecided.length === 1 ? "" : "s"} still need{undecided.length === 1 ? "s" : ""} your answer.
                </p>
              )}
              <button
                type="button"
                onClick={() => moveTo("decision")}
                disabled={undecided.length > 0 || answers.length === 0}
                className="rounded-md bg-primary px-5 py-3 ui-label text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-40"
              >
                Check answers →
              </button>
            </div>
          </div>
        )}
        </div>
      )}

      {pendingClaims.length > 0 && (!guidedReviewActive || guidedStep === "decision") && <div className="product-panel space-y-4 p-4 sm:p-5">
        {guidedReviewActive && (
          <div className="border-b border-border/60 pb-4">
            <h2 className="type-title text-2xl">Your decision for {ticker}</h2>
            <ul className="mt-3 divide-y">
              {pendingClaims.map(claim => (
                <li key={claimKey(claim)} className="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm">
                  <span className="max-w-xl">{claim.claim_id ? cleanRichText(claim.label) : writtenCaseCopy.fallback}</span>
                  <strong className="font-medium">{VERDICTS[decisions[claimKey(claim)]] ?? "Not answered"}</strong>
                </li>
              ))}
            </ul>
            <p className="mt-1 text-sm text-muted-foreground">This will be saved in {ticker}’s history.</p>
          </div>
        )}
        {anyBroken && (
          <div className="space-y-2">
            <p className="ui-label text-red-700">
              Part of {possessiveSubject} broke — what happens now?
            </p>
            <p className="text-sm text-muted-foreground">This changes how penKeep tracks {ticker}. It won’t place a trade.</p>
            <div className="grid gap-2 sm:grid-cols-3">
              {(
                [
                  { value: "keep_lowered", label: "Keep monitoring", detail: data.thesis_confidence === "low" ? "Keep confidence at low." : "Lower your confidence in the case." },
                  { value: "rewrite", label: `Rewrite the ${subjectWord}`, detail: "Update what must be true before monitoring continues." },
                  { value: "invalidate", label: `Mark the ${subjectWord} broken`, detail: "Close it and save why." },
                ] as const
              ).map((option) => (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setThesisAction(option.value)}
                  aria-pressed={thesisAction === option.value}
                  className={`rounded-md border p-3 text-left transition-colors ${
                    thesisAction === option.value
                      ? "border-red-500/40 bg-red-500/8"
                      : "border-border/70 bg-background/70 hover:bg-background"
                  }`}
                >
                  <p className="font-sans text-sm text-foreground">{option.label}</p>
                  <p className="mt-1 font-sans text-xs leading-relaxed text-foreground/70">{option.detail}</p>
                </button>
              ))}
            </div>
            {thesisAction === "invalidate" && <DecisionPrompt moment="close" />}
          </div>
        )}

        {lowersConfidence && (
          <p className="text-sm text-muted-foreground" role="status">
            {data.thesis_confidence === "low"
              ? "Your confidence is already low. We’ll record your answer without changing it."
              : `Saving will lower your confidence in ${ticker} by one level${data.thesis_confidence ? `, from ${data.thesis_confidence} to ${data.thesis_confidence === "high" ? "medium" : "low"}` : ""}.`}
          </p>
        )}

        <div className="space-y-2">
          <label htmlFor="decision-note" className="ui-label text-muted-foreground">Note (optional)</label>
          <Textarea id="decision-note"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            placeholder="What influenced your decision?"
            className="min-h-20 bg-background/85"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          {guidedReviewActive && (
            <button
              type="button"
              onClick={() => moveTo("evidence")}
              className="ui-label text-muted-foreground transition-colors hover:text-foreground"
            >
              ← Back to evidence
            </button>
          )}
          {!guidedReviewActive && undecided.length > 0 && (
            <p className="text-sm text-muted-foreground">{undecided.length} left to answer</p>
          )}
          <button
            type="button"
            onClick={() => void handleSubmit()}
            disabled={!canSubmit}
            className="min-h-11 bg-primary px-5 py-2.5 ui-label rounded-md text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-40"
          >
            {submitting ? "Recording…" : "Save decision"}
          </button>
        </div>
      </div>}
    </div>
  );
}

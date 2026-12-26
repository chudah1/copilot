"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { InfoTip } from "@/components/ui/info-tip";
import { directReading, evidenceSourceUrl, firstEvidenceCheckStatus, isDirectSignal, type EvidenceCheckPass } from "@/lib/first-evidence-check";
import { signalCheck } from "@/lib/check-receipt";
import { cleanRichText } from "@/lib/text";
import { CheckReceipt } from "./check-receipt";
import { formatDate } from "@/lib/utils";
import type {
  ConfirmDecompositionRequest,
  MonitoringEvent,
  ThesisDecompositionClaim,
  ThesisDecompositionEntity,
  ThesisDecompositionEnvelope,
} from "@/types";

interface Props {
  envelope: ThesisDecompositionEnvelope | null;
  pass: EvidenceCheckPass | null;
  events: MonitoringEvent[];
  coverageLoading: boolean;
  coverageFailed: boolean;
  loading: boolean;
  saving: boolean;
  onGenerate: () => Promise<void>;
  onConfirm: (payload: ConfirmDecompositionRequest) => Promise<void>;
}

const CLAIM_TYPE_LABELS: Record<string, string> = {
  must_remain_true: "Must hold",
  what_would_change_my_mind: "Exit trigger",
  why_own_it: "Bull case",
  thesis: "Core belief",
};

// ── Helpers ──────────────────────────────────────────────────────────────────

function collectInitialSelections(envelope: ThesisDecompositionEnvelope | null) {
  const next = new Set<string>();
  if (!envelope?.decomposition) return next;
  for (const claim of envelope.decomposition.claims) {
    for (const entity of claim.entities) {
      for (const signal of entity.signals) {
        if (signal.active || signal.user_confirmed === true) {
          next.add(signal.id);
        }
      }
    }
  }
  return next;
}

function entitySelectionState(entity: ThesisDecompositionEntity, selectedSignalIds: Set<string>) {
  return entity.signals.some((signal) => selectedSignalIds.has(signal.id));
}

function hasSelectionChanges(envelope: ThesisDecompositionEnvelope | null, selectedSignalIds: Set<string>) {
  if (!envelope?.decomposition) return false;
  for (const claim of envelope.decomposition.claims) {
    for (const entity of claim.entities) {
      for (const signal of entity.signals) {
        const initial = signal.active || signal.user_confirmed === true;
        const current = selectedSignalIds.has(signal.id);
        if (initial !== current) return true;
      }
    }
  }
  return false;
}

function buildConfirmationPayload(
  decompositionId: string,
  claims: ThesisDecompositionClaim[],
  selectedSignalIds: Set<string>,
): ConfirmDecompositionRequest {
  const entities: ConfirmDecompositionRequest["entities"] = [];
  const signals: ConfirmDecompositionRequest["signals"] = [];
  for (const claim of claims) {
    for (const entity of claim.entities) {
      entities.push({ id: entity.id, user_confirmed: entitySelectionState(entity, selectedSignalIds) });
      for (const signal of entity.signals) {
        const selected = selectedSignalIds.has(signal.id);
        signals.push({ id: signal.id, user_confirmed: selected, active: selected });
      }
    }
  }
  return { decomposition_id: decompositionId, entities, signals };
}

// ── Component ─────────────────────────────────────────────────────────────────

export function ThesisDecompositionReview({ envelope, pass, events, coverageLoading, coverageFailed, loading, saving, onGenerate, onConfirm }: Props) {
  const [selectedSignalIds, setSelectedSignalIds] = useState<Set<string>>(() => collectInitialSelections(envelope));

  const decomposition = envelope?.decomposition ?? null;
  const isPending = envelope?.status === "pending";
  const isFailed = envelope?.status === "failed";
  const isReviewable = decomposition !== null;
  const dirty = hasSelectionChanges(envelope, selectedSignalIds);

  const toggleSignal = (signalId: string) => {
    setSelectedSignalIds((current) => {
      const next = new Set(current);
      if (next.has(signalId)) next.delete(signalId);
      else next.add(signalId);
      return next;
    });
  };

  const handleConfirm = async () => {
    if (!decomposition) return;
    await onConfirm(buildConfirmationPayload(decomposition.id, decomposition.claims, selectedSignalIds));
  };

  // ── Loading ─────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="product-panel p-5 sm:p-6">
        <div className="flex items-center gap-3">
          <span className="ui-label text-muted-foreground animate-pulse">
            Building signal map…
          </span>
        </div>
      </div>
    );
  }

  // ── No decomposition yet ─────────────────────────────────────────────────

  if (!envelope) {
    return (
      <div className="product-panel p-5 sm:p-6 space-y-4">
        <div className="space-y-1">
          <p className="ui-label text-muted-foreground">
            Signal setup
          </p>
          <p className="font-sans font-medium text-base leading-snug text-foreground">
            Turn the thesis into signals.
          </p>
        </div>
        <p className="font-sans text-sm text-muted-foreground leading-relaxed max-w-lg">
          We pull out what has to stay true and suggest what to watch.
        </p>
        <div className="flex items-center gap-4 pt-1">
          <button
            onClick={onGenerate}
            className="ui-label rounded-md bg-primary text-primary-foreground px-5 py-2.5 hover:bg-primary/90 transition-colors"
          >
            Generate signals
          </button>
          <span className="text-muted-foreground/80 ui-label">
            About 30s
          </span>
        </div>
      </div>
    );
  }

  // ── Failed / pending without decomposition ───────────────────────────────

  if ((isPending || isFailed) && !isReviewable) {
    return (
      <div className="product-panel border border-red-200/60 bg-red-500/5 p-5 sm:p-6 space-y-3">
        <p className="ui-label text-red-600">
          Signal setup failed
        </p>
        {envelope.message && (
          <p className="font-sans text-sm text-foreground/80 leading-relaxed">{envelope.message}</p>
        )}
        <p className="font-sans text-sm text-muted-foreground leading-relaxed">
          Add more specific conditions, then retry.
        </p>
        <button
          onClick={onGenerate}
          className="ui-label border border-border text-foreground/70 hover:text-foreground px-4 py-2 transition-colors"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!decomposition) return null;

  // ── Main decomposition display ───────────────────────────────────────────

  const allSignals = decomposition.claims.flatMap((c) => c.entities.flatMap((e) => e.signals));
  const totalSignals = allSignals.length;
  const activeCount = allSignals.filter((s) => selectedSignalIds.has(s.id)).length;
  const sourceStatus = firstEvidenceCheckStatus(pass, coverageFailed);
  const lastCheck = coverageLoading ? "Loading…" : coverageFailed ? "Couldn’t load results"
    : !pass?.finished_at ? "No results yet"
    : `${formatDate(pass.finished_at)} · ${sourceStatus === "complete" ? "Complete" : sourceStatus === "partial" ? "Partial" : "Unavailable"}`;
  const needsExplicitConfirmation =
    envelope.status === "draft" || envelope.status === "partially_confirmed";
  const showPrimaryConfirm = dirty || needsExplicitConfirmation;
  const primaryButtonLabel = saving
    ? "Saving…"
    : !dirty && envelope.status === "draft"
      ? "Use setup"
      : !dirty && envelope.status === "partially_confirmed"
        ? "Keep setup"
        : "Save setup";

  return (
    <div className="space-y-6">

      {/* Status strip */}
      <div className="product-panel p-5 sm:p-6">
        <div className="flex items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-1.5">
              <p className="ui-label text-muted-foreground">
                Signal setup
              </p>
              <InfoTip label="Signal setup">
                Select the changes that matter to your reason. A selected check may not have a direct data source.
              </InfoTip>
            </div>
            <p className="font-sans text-sm leading-relaxed text-foreground/80">
              Choose what would change your mind.
            </p>
          </div>
          <span className={`shrink-0 ui-label ${
            envelope.status === "confirmed" ? "text-emerald-700"
            : envelope.status === "partially_confirmed" ? "text-amber-700"
            : "text-muted-foreground/80"
          }`}>
            {envelope.status.replaceAll("_", " ")}
          </span>
        </div>

        <dl className="mt-4 flex flex-wrap gap-x-10 gap-y-3 border-t border-border/60 pt-4">
          <div>
            <dt className="ui-label text-muted-foreground">Selected</dt>
            <dd className="mt-1 text-sm font-medium tabular-nums">{activeCount} of {totalSignals}</dd>
          </div>
          <div>
            <dt className="ui-label text-muted-foreground">Last evidence check</dt>
            <dd className="mt-1 text-sm font-medium">{lastCheck}</dd>
          </div>
        </dl>
        {!coverageFailed && !coverageLoading && <CheckReceipt pass={pass} />}

        {!dirty && envelope.status === "draft" && activeCount > 0 && (
          <p className="mt-4 inline-block border border-primary/20 px-2 py-1 ui-label text-primary/80">
            Setup ready
          </p>
        )}
      </div>

      {/* Claims */}
      <div className="space-y-8">
        {decomposition.claims.map((claim, claimIndex) => {
          const claimActiveSignals = claim.entities
            .flatMap((e) => e.signals)
            .filter((s) => selectedSignalIds.has(s.id)).length;

          return (
            <motion.div
              key={claim.id}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.2, delay: claimIndex * 0.05 }}
              className="space-y-4"
            >
              {/* Claim header */}
              <div className="space-y-2">
                <div className="flex items-center gap-3">
                  {claim.claim_type && (
                    <span className="ui-label text-muted-foreground border border-border/60 px-1.5 py-0.5">
                      {CLAIM_TYPE_LABELS[claim.claim_type] ?? claim.claim_type.replaceAll("_", " ")}
                    </span>
                  )}
                  <span className="text-xs text-muted-foreground/80 tabular-nums">
                    {claimActiveSignals} selected
                  </span>
                </div>
                <blockquote className="product-panel border border-border/60 bg-background/72 px-4 py-3">
                  <p className="font-sans text-base leading-relaxed text-foreground">
                    &ldquo;{claim.claim_text}&rdquo;
                  </p>
                </blockquote>
              </div>

              {/* Entities + Signals */}
              <div className="space-y-4 pl-1">
                {claim.entities.map((entity) => {
                  const entityActive = entitySelectionState(entity, selectedSignalIds);
                  return (
                    <div key={entity.id} className="space-y-2">
                      {/* Entity header */}
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className={`text-xs font-medium tracking-[0.12em] ${entityActive ? "text-foreground" : "text-muted-foreground"}`}>
                          {entity.entity_name}
                          {entity.entity_ticker ? ` (${entity.entity_ticker})` : ""}
                        </span>
                        {entity.entity_type && (
                          <span className="ui-label text-muted-foreground/80 border border-border/50 px-1 py-px">
                            {entity.entity_type.replaceAll("_", " ")}
                          </span>
                        )}
                        {entity.confirmation_required && (
                          <span className="ui-label text-amber-700 border border-amber-200 px-1 py-px">
                            check source
                          </span>
                        )}
                      </div>
                      {entity.rationale && (
                        <p className="font-sans text-xs text-foreground/70 leading-relaxed">
                          {entity.rationale}
                        </p>
                      )}

                      {/* Signal rows */}
                      <div className="space-y-1">
                        {entity.signals.map((signal) => {
                          const selected = selectedSignalIds.has(signal.id);
                          const direct = isDirectSignal(signal.signal_type, entity.entity_type);
                          const check = selected && !coverageLoading && !coverageFailed
                            ? signalCheck(pass, signal.id, events) : null;
                          const event = check?.event;
                          const url = evidenceSourceUrl(event?.source_url ?? null);
                          return (
                            <div key={signal.id}>
                            <button
                              aria-pressed={selected}
                              onClick={() => toggleSignal(signal.id)}
                              className={`product-panel w-full flex items-start gap-3 px-4 py-3 text-left transition-all duration-150 border ${
                                selected
                                  ? "border-emerald-500/30 bg-emerald-500/5 hover:bg-emerald-500/8"
                                  : "border-border/50 bg-background/72 hover:border-foreground/20"
                              }`}
                            >
                              {/* Toggle dot */}
                              <span className={`font-mono text-[12px] mt-[1px] shrink-0 transition-colors ${
                                selected ? "text-emerald-600" : "text-muted-foreground/80"
                              }`}>
                                {selected ? "●" : "○"}
                              </span>

                              {/* Signal content */}
                              <div className="min-w-0 flex-1 space-y-1">
                                <div className="flex items-center gap-2 flex-wrap">
                                  <p className={`font-sans text-[13px] leading-tight transition-colors ${
                                    selected ? "text-foreground" : "text-muted-foreground"
                                  }`}>
                                    {signal.signal_label ?? signal.signal_type.replaceAll("_", " ")}
                                  </p>
                                  <span className="text-xs text-muted-foreground/80 border border-border/40 px-1 py-px">
                                    {signal.signal_type.replaceAll("_", " ")}
                                  </span>
                                  {signal.confirmation_required && !signal.active && (
                                    <span className="text-xs text-amber-700/70 border border-amber-200/60 px-1 py-px">
                                      review first
                                    </span>
                                  )}
                                </div>
                                {signal.rationale && (
                                  <p className="font-sans text-xs text-foreground/70 leading-relaxed">
                                    {signal.rationale}
                                  </p>
                                )}
                                {check && (
                                  <p className="font-sans text-xs font-medium leading-relaxed tabular-nums text-foreground/80">
                                    {direct ? directReading(pass, signal.id) : check.label}
                                    {!direct && check.date && <> · {formatDate(check.date)}</>}
                                  </p>
                                )}
                              </div>
                            </button>
                            {event && <details className="mx-4 my-2 text-xs leading-relaxed text-muted-foreground">
                              <summary className="cursor-pointer text-primary">{direct ? check?.label : "Why"} · {event.title}</summary>
                              <p className="mt-1">{cleanRichText(event.ai_analysis || event.evidence_summary || event.summary)}</p>
                              {url && <a className="text-primary underline underline-offset-4" href={url} target="_blank" rel="noopener noreferrer">Read source ↗</a>}
                            </details>}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Divider between claims */}
              {claimIndex < decomposition.claims.length - 1 && (
                <div className="h-px bg-border/30 mt-6" />
              )}
            </motion.div>
          );
        })}
      </div>

      {/* Footer: meta + actions */}
      <div className="border-t border-border/40 pt-4 flex items-center justify-between gap-4 flex-wrap">
        <div className="space-y-1">
          <div className="flex items-center gap-3 flex-wrap">
            <p className="text-xs text-muted-foreground/80">
              Generated {formatDate(decomposition.created_at)}
            </p>
          </div>
          {needsExplicitConfirmation && (
            <p className="font-sans text-xs text-muted-foreground leading-relaxed">
              {activeCount > 0
                ? "We pre-picked the best match. Keep it or tweak it."
                : "Pick at least one signal, then confirm."}
            </p>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onGenerate}
            className="border border-border/60 bg-background/72 px-3 py-1.5 ui-label text-muted-foreground transition-colors hover:border-border hover:text-foreground"
          >
            Regenerate
          </button>

          <AnimatePresence>
            {showPrimaryConfirm && (
              <motion.button
                initial={{ opacity: 0, x: 6 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: 6 }}
                transition={{ duration: 0.15 }}
                onClick={handleConfirm}
                disabled={saving || activeCount === 0}
                className="ui-label bg-primary text-primary-foreground px-4 py-1.5 hover:bg-primary/90 transition-colors disabled:opacity-50"
              >
                {primaryButtonLabel}
              </motion.button>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}

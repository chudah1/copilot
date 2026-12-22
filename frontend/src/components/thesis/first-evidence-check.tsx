import { Button } from "@/components/ui/button";
import { HistoricalAuditCard } from "./historical-audit-card";
import { evidenceSourceUrl, firstEvidenceCheckStatus, type EvidenceCheckPass } from "@/lib/first-evidence-check";
import { cleanRichText } from "@/lib/text";
import type { HistoricalAuditResponse, MonitoringEvent, Thesis } from "@/types";

interface Props {
  thesis: Thesis;
  previewItems: { key: string; label: string }[];
  pass: EvidenceCheckPass | null;
  stoppedWaiting: boolean;
  finding: MonitoringEvent | null;
  audit: HistoricalAuditResponse | null;
  checksConfirmed: boolean;
  preparingChecks: boolean;
  decisionPending: boolean;
  onSetUpChecks: () => void;
  onViewChanges: () => void;
}

const findingLabels = {
  supports: "Supports your reason",
  threatens: "Challenges your reason",
  review: "Worth a closer look",
};

export function FirstEvidenceCheck({
  thesis, previewItems, pass, stoppedWaiting, finding, audit, checksConfirmed,
  preparingChecks, decisionPending, onSetUpChecks, onViewChanges,
}: Props) {
  const status = firstEvidenceCheckStatus(pass, stoppedWaiting);
  const source = evidenceSourceUrl(finding?.source_url ?? null);
  const verdict = finding?.verdict;
  const findingLabel = verdict && verdict !== "neutral" ? findingLabels[verdict] : null;

  return (
    <section id="first-evidence-check" aria-labelledby="first-evidence-heading" className="product-panel border border-border/70 bg-background/85 p-5 sm:p-7">
      <div>
        <p className="ui-label text-primary">Reason saved</p>
        <h2 id="first-evidence-heading" className="mt-2 type-title text-3xl text-foreground">Your first evidence check</h2>
      </div>

      <div className="mt-5 grid gap-5 border-y border-border/60 py-4 sm:grid-cols-2">
        <div className="min-w-0">
          <h3 className="font-sans text-xs font-medium text-muted-foreground">Your saved reason</h3>
          <blockquote className="mt-2 whitespace-pre-line break-words font-sans text-sm leading-relaxed text-foreground/90">{thesis.why_own_it}</blockquote>
        </div>
        <div className="min-w-0">
          <h3 className="font-sans text-xs font-medium text-muted-foreground">{checksConfirmed ? "What we’re watching" : "What we’re checking"}</h3>
          {previewItems.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1 pl-4 font-sans text-sm leading-relaxed text-foreground/90">
              {previewItems.slice(0, 3).map((item) => <li key={item.key}>{item.label}</li>)}
            </ul>
          ) : (
            <p className="mt-2 whitespace-pre-line break-words font-sans text-sm leading-relaxed text-foreground/90">
              {thesis.must_remain_true || thesis.what_would_change_my_mind || "Recent evidence that supports or challenges your reason."}
            </p>
          )}
        </div>
      </div>

      <div className="mt-5">
        <h3 className="font-sans text-xs font-medium text-muted-foreground">What we found</h3>
        <div aria-live="polite" className="mt-2 font-sans text-sm leading-relaxed text-foreground/90">
          {finding ? (
            <div className="min-w-0 break-words">
              {findingLabel && <p className="font-medium text-primary">{findingLabel}</p>}
              <p className="mt-1">{cleanRichText(finding.summary || finding.title)}</p>
              {source && <a href={source} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-primary underline underline-offset-4">View source ↗</a>}
            </div>
          ) : status === "complete" ? (
            <p>We found nothing in the sources we checked that directly tests your reason.</p>
          ) : status === "checking" ? (
            <p>We’re checking recent evidence against your reason. You can keep exploring while it runs.</p>
          ) : null}
          {status === "unavailable" && (
            <p className={finding ? "mt-2 text-muted-foreground" : undefined}>
              {pass?.finished_at ? "We couldn’t complete the latest check." : "We couldn’t confirm a result yet."} Use Check now under More to try again.
            </p>
          )}
          {status === "partial" && <p className={finding ? "mt-2 text-muted-foreground" : undefined}>Some sources couldn’t be checked. {finding ? "The finding above is from the sources we could check." : "We found nothing directly relevant in the sources we could check."}</p>}
        </div>
      </div>

      <div className="mt-5 flex flex-wrap gap-2">
        {(status !== "checking" || finding) && (
          <Button type="button" onClick={onViewChanges}>{decisionPending ? "Review evidence" : "View position changes"}</Button>
        )}
        {!checksConfirmed && (
          <Button type="button" variant="outline" loading={preparingChecks} onClick={onSetUpChecks}>Review monitoring checks</Button>
        )}
      </div>

      {checksConfirmed && (
        <div className="mt-5">
          <HistoricalAuditCard audit={audit} />
        </div>
      )}
    </section>
  );
}

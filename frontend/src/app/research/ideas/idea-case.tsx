"use client";

import { useState } from "react";
import { Finding } from "@/components/research/research-questions";
import { UseResearch } from "@/components/research/following";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ideaCaseFinding } from "@/lib/idea-case";
import type { IdeaCompany, IdeaTrack } from "@/lib/research-ideas";
import type { ResearchSnapshot } from "@/lib/research-report";
import styles from "./ideas.module.css";

export function IdeaCase({ company, report, track }: {
  company: IdeaCompany; report?: ResearchSnapshot; track?: IdeaTrack;
}) {
  const [draft, setDraft] = useState<ReturnType<typeof ideaCaseFinding>>(null);
  const finding = ideaCaseFinding(company, report, track);
  if (!finding && !draft) return null;
  return <>
    <button type="button" className={styles.link} aria-haspopup="dialog" onClick={() => setDraft(finding)}>
      I own {company.ticker} · Use this in my case
    </button>
    <Dialog open={!!draft} onOpenChange={open => { if (!open) setDraft(null); }}>
      {draft && <DialogContent className="max-h-[85dvh] overflow-y-auto p-5 sm:max-w-md sm:p-6">
        <DialogTitle className="pr-6">Your question for {company.name}</DialogTitle>
        <DialogDescription>Take this figure into your position. You can write why you own it or add the question to an existing reason.</DialogDescription>
        {draft.saved && <p>Showing your last saved figure. We couldn’t verify a newer one.</p>}
        <Finding item={draft.item} />
        <label className="grid gap-2 font-medium">What do you want to check?
          <textarea rows={3} className="auth-input h-auto resize-y py-3 text-base font-normal"
            value={draft.item.question} onChange={event => setDraft({ ...draft, item: { ...draft.item, question: event.target.value } })} />
        </label>
        {draft.item.question.length > 300 && <p role="alert">Shorten your question to 300 characters or fewer.</p>}
        <p className="text-xs leading-relaxed text-muted-foreground">This won’t change what you follow or mark a filing as reviewed.</p>
        <UseResearch ticker={company.ticker} questions={[draft.item]} label="Continue to my position" />
      </DialogContent>}
    </Dialog>
  </>;
}

"use client";

import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { DecisionPrompt } from "./decision-prompt";

interface PreActionCheckpointDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  investorProfile: "thesis_driven" | "hearsay_driven" | null;
  hasExistingCase: boolean;
  ticker: string;
  whyOwnIt: string;
  mustRemainTrue: string;
  changeMind: string;
  onWhyOwnItChange: (value: string) => void;
  onMustRemainTrueChange: (value: string) => void;
  onChangeMindChange: (value: string) => void;
  onConfirm: () => void;
  saving: boolean;
}

export function PreActionCheckpointDialog({
  open,
  onOpenChange,
  investorProfile,
  hasExistingCase,
  ticker,
  whyOwnIt,
  mustRemainTrue,
  changeMind,
  onWhyOwnItChange,
  onMustRemainTrueChange,
  onChangeMindChange,
  onConfirm,
  saving,
}: PreActionCheckpointDialogProps) {
  const reasonNoun = investorProfile === "hearsay_driven" ? "reason" : "thesis";
  const title = hasExistingCase
    ? `Why add to ${ticker}?`
    : `Why add ${ticker}?`;
  const description = hasExistingCase
    ? "We’ll save this note in the position’s history. Adding a position here won’t place an order."
    : `You can edit this ${reasonNoun} after you add the position. This won’t place an order.`;
  const confirmLabel = hasExistingCase ? "Save note and add" : `Add and write ${reasonNoun}`;
  const disabled = saving || whyOwnIt.trim().length < 12 || changeMind.trim().length < 12;
  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !saving && onOpenChange(nextOpen)}>
      <DialogContent className="product-panel max-h-[calc(100dvh-2rem)] max-w-2xl overflow-y-auto border border-border/70 bg-background/96 p-0 shadow-[0_24px_80px_rgba(15,23,42,0.16)]">
        <DialogHeader className="px-5 pt-5 pr-14 sm:px-6 sm:pt-6 sm:pr-14">
          <DialogTitle className="mt-2 type-title text-[1.85rem] leading-tight">
            {title}
          </DialogTitle>
          <DialogDescription className="mt-2 max-w-xl">
            {description}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 border-t border-border/60 px-5 py-5 sm:px-6">
          {open && <DecisionPrompt moment="add" />}
          <div className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="add-reason">What makes you want to add it now?</Label>
              <Textarea
                id="add-reason" minLength={12} required
                value={whyOwnIt}
                onChange={(event) => onWhyOwnItChange(event.target.value)}
                rows={4}
                placeholder="At least 12 characters"
                className="min-h-28 bg-background/85"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="add-condition">What needs to stay true? (optional)</Label>
              <Textarea
                id="add-condition"
                value={mustRemainTrue}
                onChange={(event) => onMustRemainTrueChange(event.target.value)}
                rows={4}
                placeholder="What do you expect to see in the next results?"
                className="min-h-24 bg-background/85"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="add-reconsider">What would change your mind?</Label>
              <Textarea
                id="add-reconsider" minLength={12} required
                value={changeMind}
                onChange={(event) => onChangeMindChange(event.target.value)}
                rows={4}
                placeholder="At least 12 characters"
                className="min-h-24 bg-background/85"
              />
            </div>
          </div>

          {disabled && !saving && <p className="text-sm text-muted-foreground">Write at least 12 characters in the first and last answers.</p>}
        </div>

        <DialogFooter className="mx-0 mb-0 rounded-none border-t border-border/60 px-5 py-4 sm:px-6">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={disabled}>
            {saving ? "Saving…" : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

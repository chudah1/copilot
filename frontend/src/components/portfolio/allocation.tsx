"use client";

import { useState } from "react";
import { allocationByValue, weightLabel } from "@/lib/portfolio-overview";
import { cleanTicker } from "./position-card";
import type { Holding, LivePrice } from "@/types";

const colors = ["#145840", "#69979a", "#c79349", "#9984a4"];

export function Allocation({ holdings, prices, total, onPeek }: {
  holdings: Holding[];
  prices: Record<string, LivePrice>;
  total: number;
  onPeek: (id: string) => void;
}) {
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const segments = allocationByValue(holdings, prices, total);
  if (!segments.length) return null;

  return (
    <section aria-label="Portfolio allocation" className="min-w-0 flex-1 sm:max-w-[30rem]">
      <h2 className="text-sm font-medium text-muted-foreground">Portfolio mix</h2>
      <div className="mt-3 flex h-3 overflow-hidden rounded-sm" aria-hidden>
        {segments.map(({ holding, weight }, index) => (
          <div key={holding?.id ?? "other"}
            className="border-r-2 border-background last:border-none motion-safe:transition-opacity"
            style={{ width: weight * 100 + "%", backgroundColor: colors[index],
              opacity: highlighted && highlighted !== holding?.id ? 0.35 : 1 }} />
        ))}
      </div>
      <ul className="mt-1 flex flex-wrap gap-x-4 text-[13px] tabular-nums">
        {segments.map(({ holding, weight }, index) => {
          const content = <>
            <span className="size-2 shrink-0 rounded-sm" style={{ backgroundColor: colors[index] }} />
            <span className="font-medium">{holding ? cleanTicker(holding.ticker) : "Other"}</span>
            <span className="text-muted-foreground">{weightLabel(weight * 100)}</span>
          </>;
          return (
            <li key={holding?.id ?? "other"} className="flex min-h-11 items-center gap-1.5">
              {holding ? (
                <button type="button" aria-haspopup="dialog"
                  aria-label={`Preview ${holding.name || holding.ticker}, ${weightLabel(weight * 100)} of portfolio`}
                  className="flex min-h-11 items-center gap-1.5 hover:text-primary hover:underline underline-offset-4"
                  onPointerEnter={() => setHighlighted(holding.id)} onPointerLeave={() => setHighlighted(null)}
                  onFocus={() => setHighlighted(holding.id)} onBlur={() => setHighlighted(null)}
                  onClick={() => onPeek(holding.id)}>
                  {content}
                </button>
              ) : content}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { TickerSearch } from "@/components/portfolio/ticker-search";
import { DecisionPrompt } from "@/components/dashboard/decision-prompt";
import type { Holding } from "@/types";

interface QuickAddHoldingProps {
  onAdd: () => void;
}

export function QuickAddHolding({ onAdd }: QuickAddHoldingProps) {
  const [ticker, setTicker] = useState("");
  const [name, setName] = useState("");
  const [quantity, setQuantity] = useState("");
  const [avgCost, setAvgCost] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selectedLabel = name.trim();

  const handleSelect = (selectedTicker: string, selectedName: string) => {
    setTicker(selectedTicker);
    setName(selectedName);
  };

  const handleSubmit = async () => {
    if (!ticker || !quantity || !avgCost) return;
    try {
      setLoading(true);
      setError(null);
      await api.post<Holding>("/api/portfolio/holdings", {
        ticker: ticker.toUpperCase(),
        name: name || ticker.toUpperCase(),
        quantity: parseFloat(quantity),
        average_cost_basis: parseFloat(avgCost),
      });
      setTicker("");
      setName("");
      setQuantity("");
      setAvgCost("");
      onAdd();
    } catch (error) {
      setError(getErrorMessage(error, "Couldn’t add this holding. Try again."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void handleSubmit();
      }}
      className="product-panel space-y-4 p-4"
    >
      {ticker && <DecisionPrompt moment="add" />}
      <div className="grid gap-3 sm:grid-cols-[minmax(10rem,1.6fr)_6rem_7.5rem_auto]">
        <div className="space-y-1">
          <p className="ui-label text-muted-foreground">
            Ticker
          </p>
          <div className="min-w-0">
            <TickerSearch
              autoFocus
              value={ticker}
              onChange={(nextTicker) => {
                setTicker(nextTicker);
                setName("");
              }}
              onSelect={handleSelect}
            />
          </div>
        </div>
        <div className="space-y-1">
          <p className="ui-label text-muted-foreground">
            Shares
          </p>
          <Input
            type="number"
            aria-label="Shares"
            placeholder="0"
            min="0.000001"
            step="any"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}

            disabled={loading}
          />
        </div>
        <div className="space-y-1">
          <p className="ui-label text-muted-foreground">
            Cost per share
          </p>
          <Input
            type="number"
            aria-label="Average cost"
            step="any"
            min="0.000001"
            placeholder="0.00"
            value={avgCost}
            onChange={(e) => setAvgCost(e.target.value)}

            disabled={loading}
          />
        </div>
        <div className="flex items-end">
          <Button type="submit" loading={loading} disabled={loading || !ticker || !quantity || !avgCost} className="w-full sm:w-auto">
            {loading ? "Adding" : "Add position"}
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border/60 pt-3">
        {selectedLabel ? (
          <p className="font-sans text-xs text-foreground/72">
            Adding <span className="font-medium text-foreground">{selectedLabel}</span>
            {ticker ? ` (${ticker})` : ""}.
          </p>
        ) : ticker ? (
          <p className="font-sans text-xs text-muted-foreground">
            Pick the listed company match to confirm the symbol before you add it.
          </p>
        ) : (
          <p className="font-sans text-xs text-muted-foreground">
            Enter the average price you paid per share.
          </p>
        )}

        {loading && (
          <p className="font-sans text-xs text-primary">
            Saving the position and refreshing the dashboard…
          </p>
        )}

        {ticker.toUpperCase().endsWith(".L") && (
          <p className="text-xs text-muted-foreground">If the price is in pence, enter pounds. For 250p, enter 2.50.</p>
        )}
        {error && <p role="alert" className="font-sans text-xs text-red-600">{error}</p>}
      </div>
    </form>
  );
}

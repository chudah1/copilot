import type { Holding, Thesis } from "@/types";

export type InvestorProfile = "thesis_driven" | "hearsay_driven";

export interface WizardState {
  holdingId: string | null;
  investorProfile: InvestorProfile;
  answer1: string;
  answer2: string;
}

export const EMPTY_WIZARD_STATE: WizardState = {
  holdingId: null,
  investorProfile: "thesis_driven",
  answer1: "",
  answer2: "",
};

// Research always refers to an explicit company. Never fall back to the
// largest holding or choose between duplicate imports on the user's behalf.
export function researchPosition(ticker: string, holdings: Holding[], current: Thesis[]) {
  const matches = holdings.filter(h => h.ticker.toUpperCase() === ticker.toUpperCase());
  if (!matches.length) return { action: "add" } as const;
  if (matches.length > 1) return { action: "ambiguous" } as const;
  const holdingId = matches[0].id;
  const thesis = current.find(t => t.holding_id === holdingId);
  return thesis
    ? { action: "attach", holdingId, thesis } as const
    : { action: "write", holdingId } as const;
}

export function resolveInitialWizardState(
  stored: WizardState,
  options: { queryHoldingId: string | null; freshImport: boolean },
): WizardState {
  const baseState = options.freshImport
    ? { ...EMPTY_WIZARD_STATE, investorProfile: stored.investorProfile }
    : stored;

  return options.queryHoldingId
    ? { ...baseState, holdingId: options.queryHoldingId }
    : baseState;
}

function holdingSelectionValue(holding: Holding): number {
  if (holding.current_value !== null && Number.isFinite(holding.current_value)) {
    return holding.current_value;
  }

  const costValue = holding.quantity * holding.average_cost_basis;
  return Number.isFinite(costValue) ? costValue : 0;
}

export function selectLargestUncoveredHolding(
  holdings: Holding[],
  theses: Thesis[],
): Holding | null {
  const coveredHoldingIds = new Set(theses.map((thesis) => thesis.holding_id));
  return holdings
    .filter((holding) => !coveredHoldingIds.has(holding.id))
    .sort((a, b) => {
      const valueDifference = holdingSelectionValue(b) - holdingSelectionValue(a);
      return valueDifference || a.ticker.localeCompare(b.ticker);
    })[0] ?? null;
}

export function recoverWizardStateForMissingHolding(
  holdings: Holding[],
  theses: Thesis[],
  previous: WizardState,
): WizardState | null {
  const nextHolding = selectLargestUncoveredHolding(holdings, theses);
  if (!nextHolding) return null;

  return {
    holdingId: nextHolding.id,
    investorProfile: previous.investorProfile,
    answer1: "",
    answer2: "",
  };
}

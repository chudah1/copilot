import type { Holding, PortfolioPulse, Thesis } from "@/types";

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

// The API resolves legacy broker symbols. Research itself can also be opened
// with a US broker symbol or Berkshire share-class alias; never strip exchanges.
function researchTicker(ticker: string) {
  const symbol = ticker.trim().toUpperCase().replace(/^([A-Z0-9.-]+)_US_(?:EQ|ETF)$/, "$1");
  return symbol === "BRK.A" || symbol === "BRK.B" ? symbol.replace(".", "-") : symbol;
}

export function matchesResearchListing(ticker: string, holding: Pick<Holding, "ticker" | "canonical_ticker">) {
  return holding.ticker.toUpperCase() === ticker.toUpperCase()
    || (holding.canonical_ticker ?? researchTicker(holding.ticker)) === researchTicker(ticker);
}

// Never fall back to the largest holding or choose between duplicate imports.
export function researchPosition(ticker: string, holdings: Holding[], current: Thesis[]) {
  const matches = holdings.filter(h => matchesResearchListing(ticker, h));
  if (!matches.length) return { action: "add" } as const;
  if (matches.length > 1) return { action: "ambiguous" } as const;
  const holdingId = matches[0].id;
  const thesis = current.find(t => t.holding_id === holdingId);
  return thesis
    ? { action: "attach", holdingId, thesis, positionTicker: matches[0].ticker } as const
    : { action: "write", holdingId } as const;
}

export function resolveInitialWizardState(
  stored: WizardState,
  options: { queryHoldingId: string | null; freshImport: boolean },
): WizardState {
  const baseState = options.freshImport || (options.queryHoldingId && stored.holdingId !== options.queryHoldingId)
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

export function afterFirstReview(holdings: Holding[], portfolio: PortfolioPulse | null, reviewedId: string) {
  const rows = portfolio?.pulses;
  if (!rows || rows.some(row => row.unresolved_event_count > 0 ||
    (row.pulse_status === "review" && row.pulse_basis !== "missing_case"))) return null;
  if (!rows.some(row => row.holding_id === reviewedId && row.has_thesis && row.unresolved_event_count === 0)) return null;
  const missing = holdings.filter(holding => holding.id !== reviewedId &&
    rows.some(row => row.holding_id === holding.id && row.has_thesis === false));
  const next = selectLargestUncoveredHolding(missing, []);
  return next ? {
    title: "Your review is saved.",
    body: `You haven’t written down why you own ${next.name || next.ticker} yet.`,
    ctaLabel: `Write my reason for ${next.ticker}`,
    href: "/onboarding?source=next&holding_id=" + encodeURIComponent(next.id),
  } : {
    title: "Your review is saved.",
    body: "Choose when you want your portfolio digest.",
    ctaLabel: "Check my digest schedule",
    href: "/settings#digest-schedule",
  };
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

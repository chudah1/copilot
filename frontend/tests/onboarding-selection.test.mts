import assert from "node:assert/strict";
import test from "node:test";

import {
  afterFirstReview,
  matchesResearchListing,
  recoverWizardStateForMissingHolding,
  researchPosition,
  resolveInitialWizardState,
  selectLargestUncoveredHolding,
  type WizardState,
} from "../src/lib/onboarding-wizard.ts";
import type { Holding, Thesis, PortfolioPulse } from "../src/types/index.ts";

test("a resolved review can invite one uncovered holding, never displace an active review", () => {
  const holdings = [holding("first", "V", 1, 10, 10), holding("next", "MA", 1, 20, 20)];
  const pulse = { pulses: [
    { holding_id: "first", has_thesis: true, unresolved_event_count: 0, pulse_status: "intact" },
    { holding_id: "next", has_thesis: false, unresolved_event_count: 0, pulse_status: "review", pulse_basis: "missing_case" },
  ] } as PortfolioPulse;
  assert.equal(afterFirstReview(holdings, pulse, "first")?.href, "/onboarding?source=next&holding_id=next");
  pulse.pulses[1].pulse_basis = "case_review";
  pulse.pulses[1].has_thesis = true;
  assert.equal(afterFirstReview(holdings, pulse, "first"), null);
  pulse.pulses[1].pulse_status = "intact";
  assert.equal(afterFirstReview(holdings, pulse, "first")?.href, "/settings#digest-schedule");
  assert.equal(afterFirstReview(holdings, null, "first"), null);
  const initial = resolveInitialWizardState({
    holdingId: "first", answer1: "old", answer2: "answer", investorProfile: "thesis_driven",
  }, { queryHoldingId: "next", freshImport: false });
  assert.equal(initial.answer1 + initial.answer2, "");
});

function holding(
  id: string,
  ticker: string,
  quantity: number,
  averageCostBasis: number,
  currentValue: number | null,
): Holding {
  return {
    id,
    ticker,
    name: ticker,
    exchange: null,
    quantity,
    average_cost_basis: averageCostBasis,
    average_cost_native: null,
    currency: "GBP",
    current_price: null,
    current_value: currentValue,
    sector: null,
    geography: null,
    asset_class: null,
    last_updated_at: "2026-07-22T12:00:00Z",
  };
}

test("research never selects a different position just because it is larger", () => {
  const other = holding("big", "COST.L", 100, 500, null);
  const owned = holding("small", "cost", 1, 500, null);
  const otherReason = { holding_id: other.id, status: "active" } as Thesis;
  assert.deepEqual(researchPosition("COST", [other], [otherReason]), { action: "add" });
  assert.deepEqual(researchPosition("COST", [other, owned], [otherReason]), { action: "write", holdingId: owned.id });
  assert.deepEqual(researchPosition("COST", [owned, { ...owned, id: "duplicate" }], []), { action: "ambiguous" });
});

test("an existing reason, including an unfinished draft, can only receive a note", () => {
  const owned = holding("position", "COST", 1, 500, null);
  for (const status of ["draft", "active", "needs_review"]) {
    const thesis = { holding_id: owned.id, status } as Thesis;
    assert.deepEqual(researchPosition("COST", [owned], [thesis]), {
      action: "attach", holdingId: owned.id, positionTicker: owned.ticker, thesis,
    });
  }
});

test("legacy listings resolve to the same saved position and keep its URL", () => {
  const imported = { ...holding("original", "V_US_EQ", 2, 50, null), canonical_ticker: "V" };
  const thesis = { holding_id: imported.id, status: "active" } as Thesis;
  assert.deepEqual(researchPosition("V", [imported], []), { action: "write", holdingId: imported.id });
  assert.deepEqual(researchPosition("V", [imported], [thesis]), {
    action: "attach", holdingId: imported.id, thesis, positionTicker: "V_US_EQ",
  });
  assert.deepEqual(researchPosition("V", [imported, holding("other", "V", 1, 70, null)], [thesis]),
    { action: "ambiguous" });
  assert.ok(matchesResearchListing("brk.b", { ticker: "BRK-B" }));
  assert.ok(matchesResearchListing("BRK-B", { ticker: "BRK.B_US_EQ" }));
  assert.ok(matchesResearchListing("V", { ticker: "V_US_EQ" })); // earlier API
  assert.ok(matchesResearchListing("BARC.L", { ticker: "BARC_UK_EQ", canonical_ticker: "BARC.L" }));
  assert.ok(matchesResearchListing("BARC_UK_EQ", { ticker: "BARC_UK_EQ", canonical_ticker: "BARC.L" }));
  for (const ticker of ["V_UK_EQ", "V.L", "V_ZZ_EQ", "V_EQ", "V-A", "V_A_US_EQ"]) {
    assert.equal(matchesResearchListing("V", { ticker }), false);
  }
  assert.equal(matchesResearchListing("BRK.A", { ticker: "BRK-B" }), false);
});

test("selects the largest uncovered holding by cost when live values are unavailable", () => {
  const smallFirst = holding("small", "SMALL", 1, 100, null);
  const largeSecond = holding("large", "LARGE", 10, 200, null);

  const selected = selectLargestUncoveredHolding([smallFirst, largeSecond], []);

  assert.equal(selected?.ticker, "LARGE");
});

test("uses current market value when it is available", () => {
  const higherCost = holding("cost", "COST", 100, 100, 500);
  const higherMarketValue = holding("market", "MARKET", 1, 100, 900);

  const selected = selectLargestUncoveredHolding([higherCost, higherMarketValue], []);

  assert.equal(selected?.ticker, "MARKET");
});

test("does not select a holding that already has a written case", () => {
  const covered = holding("covered", "COVERED", 10, 200, null);
  const uncovered = holding("uncovered", "OPEN", 2, 100, null);
  const thesis = { holding_id: covered.id } as Thesis;

  const selected = selectLargestUncoveredHolding([covered, uncovered], [thesis]);

  assert.equal(selected?.ticker, "OPEN");
});

test("a fresh import clears a stale onboarding position and answers", () => {
  const stored: WizardState = {
    holdingId: "old-holding",
    investorProfile: "hearsay_driven",
    answer1: "An old answer",
    answer2: "An old break condition",
  };

  const resolved = resolveInitialWizardState(stored, {
    queryHoldingId: null,
    freshImport: true,
  });

  assert.deepEqual(resolved, {
    holdingId: null,
    investorProfile: "hearsay_driven",
    answer1: "",
    answer2: "",
  });
});

test("an explicit holding after import keeps the fresh state", () => {
  const stored: WizardState = {
    holdingId: "old-holding",
    investorProfile: "thesis_driven",
    answer1: "An old answer",
    answer2: "An old break condition",
  };

  const resolved = resolveInitialWizardState(stored, {
    queryHoldingId: "selected-holding",
    freshImport: true,
  });

  assert.equal(resolved.holdingId, "selected-holding");
  assert.equal(resolved.answer1, "");
  assert.equal(resolved.answer2, "");
});

test("recovering from a missing onboarding holding resets answers onto the next uncovered name", () => {
  const current: WizardState = {
    holdingId: "missing-holding",
    investorProfile: "thesis_driven",
    answer1: "Old draft",
    answer2: "Old break",
  };

  const covered = holding("covered", "NVDA", 5, 100, 700);
  const next = holding("next", "TSLA", 2, 200, 450);
  const thesis = { holding_id: covered.id } as Thesis;

  const recovered = recoverWizardStateForMissingHolding([covered, next], [thesis], current);

  assert.deepEqual(recovered, {
    holdingId: "next",
    investorProfile: "thesis_driven",
    answer1: "",
    answer2: "",
  });
});

test("recovering from a missing onboarding holding returns null when nothing else is uncovered", () => {
  const current: WizardState = {
    holdingId: "missing-holding",
    investorProfile: "hearsay_driven",
    answer1: "Old draft",
    answer2: "Old break",
  };

  const covered = holding("covered", "NVDA", 5, 100, 700);
  const thesis = { holding_id: covered.id } as Thesis;

  const recovered = recoverWizardStateForMissingHolding([covered], [thesis], current);

  assert.equal(recovered, null);
});

"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AuthGuard } from "@/components/layout/auth-guard";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { formatCurrency } from "@/lib/utils";
import { readResearch, clearResearch, editQuestionsHref } from "@/lib/research-intent";
import { ResearchSummary } from "@/components/research/research-questions";
import Link from "next/link";
import {
  clearPendingStressTest,
  readPendingStressTest,
} from "@/lib/stress-test-intent";
import {
  EMPTY_WIZARD_STATE,
  matchesResearchListing,
  recoverWizardStateForMissingHolding,
  resolveInitialWizardState,
  selectLargestUncoveredHolding,
  type InvestorProfile,
  type WizardState,
} from "@/lib/onboarding-wizard";
import type { Holding, HoldingContext, Thesis } from "@/types";

type Step = "QUESTION_1" | "QUESTION_2";

const PROFILE_CONTENT: Record<
  InvestorProfile,
  {
    q1: string;
    q2: string;
    q1Placeholder: string;
    q2Placeholder: string;
  }
> = {
  thesis_driven: {
    q1: "Why do you own this investment?",
    q2: "What would change your mind?",
    q1Placeholder:
      "For example: Customers keep renewing their contracts and spending more each year.",
    q2Placeholder:
      "For example: If renewals fall below 90% for two quarters in a row.",
  },
  hearsay_driven: {
    q1: "What made you buy this stock?",
    q2: "What would make you reconsider?",
    q1Placeholder:
      "e.g. Everyone was talking about AI demand, the numbers looked strong, and it felt like this company was in the right place at the right time…",
    q2Placeholder:
      "e.g. Revenue growth cools sharply, management guidance weakens, or the whole story starts depending more on hype than business results…",
  },
};

const STORAGE_KEY = "copilot_onboarding_wizard";
const STEPS: Step[] = ["QUESTION_1", "QUESTION_2"];

// Research can be started while a different onboarding answer is unfinished.
// Keep its text in the same tab as the questions, isolated by position.
function draftStore(researchId: string | null) {
  return researchId
    ? { storage: sessionStorage, key: `penkeep:reason:${researchId}` }
    : { storage: localStorage, key: STORAGE_KEY };
}

function loadState(researchId: string | null): WizardState {
  if (typeof window === "undefined") return EMPTY_WIZARD_STATE;
  try {
    const { storage, key } = draftStore(researchId);
    const parsed = JSON.parse(storage.getItem(key) ?? "{}") as Partial<WizardState>;
    return {
      holdingId: typeof parsed.holdingId === "string" ? parsed.holdingId : null,
      investorProfile: parsed.investorProfile === "hearsay_driven" ? "hearsay_driven" : "thesis_driven",
      answer1: typeof parsed.answer1 === "string" ? parsed.answer1 : "",
      answer2: typeof parsed.answer2 === "string" ? parsed.answer2 : "",
    };
  } catch {
    return EMPTY_WIZARD_STATE;
  }
}

function saveState(state: WizardState, researchId: string | null) {
  try {
    const { storage, key } = draftStore(researchId);
    storage.setItem(key, JSON.stringify(state));
  } catch {}
}

function clearState(researchId: string | null = null) {
  try {
    const { storage, key } = draftStore(researchId);
    storage.removeItem(key);
  } catch {}
}

function inferInitialStep(state: WizardState): Step {
  return state.answer1.trim() ? "QUESTION_2" : "QUESTION_1";
}

function WizardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryHoldingId = searchParams.get("holding_id");
  const source = searchParams.get("source");
  const stressTestTicker = searchParams.get("ticker")?.trim().toUpperCase() || null;
  const [research] = useState(() => source === "research" && stressTestTicker ? readResearch(stressTestTicker) : null);
  const researchId = source === "research" || source === "next" ? queryHoldingId : null;
  const [storedState] = useState(() => loadState(researchId));
  const freshImport = source === "import" || source === "stress-test" ||
    (source === "research" && storedState.holdingId !== queryHoldingId);
  const initialState = resolveInitialWizardState(storedState, {
    queryHoldingId,
    freshImport,
  });
  const pendingStressTest = source === "stress-test" && stressTestTicker
    ? readPendingStressTest(stressTestTicker)
    : null;
  const resumedInitialState = pendingStressTest?.draftThesis && !initialState.answer1.trim()
    ? { ...initialState, answer1: pendingStressTest.draftThesis }
    : initialState;

  const [step, setStep] = useState<Step>(() =>
    source === "stress-test" ? "QUESTION_1" : inferInitialStep(resumedInitialState));
  const [wizardState, setWizardState] = useState<WizardState>(resumedInitialState);
  const [holding, setHolding] = useState<HoldingContext | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [openingCheck, setOpeningCheck] = useState(false);
  const [offerProfile, setOfferProfile] = useState(false);
  const [profileChoice, setProfileChoice] = useState<InvestorProfile>();

  const profileContent = research ? {
    q1: "Why do you own it?",
    q2: "What would change your mind?",
    q1Placeholder: "What do you expect the business to keep doing?",
    q2Placeholder: "What would you need to see to know you were wrong?",
  } : PROFILE_CONTENT[profileChoice ?? wizardState.investorProfile];
  const currentStepIndex = STEPS.indexOf(step);
  const matchesResearch = research && holding && matchesResearchListing(research.ticker, holding) &&
    holding.holding_id === queryHoldingId && wizardState.holdingId === queryHoldingId && research.ticker === stressTestTicker;

  useEffect(() => {
    if (!openingCheck && (source !== "research" || matchesResearch)) {
      saveState(wizardState, researchId);
    }
  }, [wizardState, source, matchesResearch, openingCheck, researchId]);

  useEffect(() => {
    if (source !== "import") return;
    const nextParams = new URLSearchParams(searchParams.toString());
    nextParams.delete("source");
    const query = nextParams.toString();
    router.replace(`/onboarding${query ? `?${query}` : ""}`, { scroll: false });
  }, [router, searchParams, source]);

  useEffect(() => {
    api
      .get<{ investor_profile: InvestorProfile | null }>("/api/onboarding/state")
      .then((state) => {
        if (state.investor_profile) {
          setWizardState((previous) => ({ ...previous, investorProfile: state.investor_profile! }));
        } else setOfferProfile(true);
      })
      .catch(() => null);
  }, []);

  useEffect(() => {
    if (wizardState.holdingId || source === "research" || source === "next") return;
    Promise.all([
      api.get<Holding[]>("/api/portfolio/holdings"),
      api.get<Thesis[]>("/api/theses/current"),
    ])
      .then(([holdings, theses]) => {
        const nextHolding = selectLargestUncoveredHolding(holdings, theses);

        if (!nextHolding) {
          router.replace("/dashboard");
          return;
        }
        setWizardState((previous) => ({ ...previous, holdingId: nextHolding.id }));
      })
      .catch(() => router.replace("/dashboard"));
  }, [router, wizardState.holdingId, source]);

  useEffect(() => {
    if (!wizardState.holdingId) return;
    let cancelled = false;
    api
      .get<HoldingContext>(`/api/onboarding/context/${encodeURIComponent(wizardState.holdingId)}`)
      .then(item => { if (!cancelled) setHolding(item); })
      .catch((cause) => {
        if (cancelled) return;
        if (source === "next") {
          setError("We couldn’t open this position. Choose another in your portfolio.");
          return;
        }
        if (source === "research") {
          setError("We couldn't load this position. Reopen the report and try again.");
          return;
        }
        if (cause instanceof Error && cause.message === "Holding not found") {
          setHolding(null);
          setStep("QUESTION_1");
          setWizardState((previous) => ({
            ...previous,
            holdingId: null,
            answer1: "",
            answer2: "",
          }));
        }
      });
    return () => { cancelled = true; };
  }, [wizardState.holdingId, source]);

  const goTo = (nextStep: Step) => {
    setError("");
    setStep(nextStep);
  };

  const handleSkip = async () => {
    await api.post("/api/onboarding/skip").catch(() => null);
    clearState(researchId);
    router.push("/dashboard");
  };

  const recoverFromMissingHolding = async () => {
    try {
      const [holdings, theses] = await Promise.all([
        api.get<Holding[]>("/api/portfolio/holdings"),
        api.get<Thesis[]>("/api/theses/current"),
      ]);
      const recovered = recoverWizardStateForMissingHolding(holdings, theses, wizardState);
      if (!recovered) {
        clearState();
        router.replace("/dashboard");
        return;
      }

      setHolding(null);
      setError("");
      setStep("QUESTION_1");
      setWizardState(recovered);
    } catch {
      clearState();
      router.replace("/dashboard");
    }
  };

  const handleSave = async () => {
    if (saving || openingCheck || !wizardState.holdingId || !holding) return;
    if (source === "research" && !matchesResearch) return;
    if (wizardState.answer1.trim().length < 5 || wizardState.answer2.trim().length < 5) return;

    setSaving(true);
    setError("");
    try {
      const { thesis_id } = await api.post<{ thesis_id: string }>("/api/onboarding/synthesize", {
        holding_id: wizardState.holdingId,
        investor_profile: profileChoice ?? wizardState.investorProfile,
        profile_choice: profileChoice,
        question1: profileContent.q1,
        answer1: wizardState.answer1.trim(),
        question2: profileContent.q2,
        answer2: wizardState.answer2.trim(),
        complete_wizard: true,
        research: research ?? undefined,
      });
      clearState(researchId);
      if (research) clearResearch(research.ticker);
      else if (stressTestTicker) clearPendingStressTest(stressTestTicker);
      setOpeningCheck(true);
      const params = new URLSearchParams({ source: "onboarding", tab: "monitoring", first_check: thesis_id });
      router.replace(`/dashboard/positions/${encodeURIComponent(holding.ticker)}?${params}`);
    } catch (cause) {
      setOpeningCheck(false);
      if (!research && source !== "next" && cause instanceof Error && cause.message === "Holding not found") {
        await recoverFromMissingHolding();
        return;
      }
      setError(getErrorMessage(cause, "We couldn't save this yet. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  const handleDraftForMe = async () => {
    if (!holding) return;
    setDrafting(true);
    setError("");
    try {
      const draft = await api.post<{ why_own_it: string; what_would_change_my_mind: string }>(
        "/api/theses/draft",
        { ticker: holding.ticker },
      );
      setWizardState((previous) => ({
        ...previous,
        answer1: previous.answer1.trim() ? previous.answer1 : draft.why_own_it,
        answer2: previous.answer2.trim() ? previous.answer2 : draft.what_would_change_my_mind,
      }));
    } catch (cause) {
      setError(getErrorMessage(cause, "Couldn't draft a starting point — write a line yourself to continue."));
    } finally {
      setDrafting(false);
    }
  };

  const profilePicker = offerProfile && <label className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
    How do you usually find investments? (optional)
    <select value={profileChoice ?? ""} disabled={saving || openingCheck}
      className="min-h-10 max-w-full rounded-md border border-input bg-background px-2 text-foreground"
      onChange={event => setProfileChoice(event.target.value as InvestorProfile || undefined)}>
      <option value="">Choose if you like</option>
      <option value="thesis_driven">I start with my own research</option>
      <option value="hearsay_driven">I start with someone’s suggestion</option>
    </select>
  </label>;

  const renderQuestion = (
    key: "answer1" | "answer2",
    question: string,
    placeholder: string,
    onNext: () => void | Promise<void>,
  ) => (
    <form
      key={key}
      onSubmit={(event) => {
        event.preventDefault();
        void onNext();
      }}
      className="space-y-8"
    >
      <div className="space-y-3">
        {holding && <p className="text-sm font-medium text-primary">
          {holding.name || holding.ticker} · {holdingValueLabel}
        </p>}
        <h1 id="question" className="type-title text-[1.9rem] leading-[1.2] text-foreground">
          {question}
        </h1>
      </div>

      <div className="rounded-md border border-input p-4 focus-within:border-primary focus-within:ring-3 focus-within:ring-primary/10">
        <textarea
          aria-labelledby="question"
          value={wizardState[key]}
          onChange={(event) => setWizardState((previous) => ({ ...previous, [key]: event.target.value }))}
          placeholder={placeholder}
          rows={6}
          autoFocus
          disabled={saving || openingCheck}
          className="w-full resize-none bg-transparent text-base leading-relaxed text-foreground outline-none placeholder:text-muted-foreground/50 font-sans"
        />
        {key === "answer2" && saving && <p role="status" className="text-sm text-muted-foreground">Saving your reason…</p>}
      </div>

      {key === "answer1" && profilePicker}
      {error && <p className="font-mono text-sm text-red-600">{error}</p>}

      {key === "answer2" && (saving || openingCheck) && !error && (
        <div role="status" className="border border-border/70 bg-background/55 px-4 py-3">
          <p className="ui-label text-primary">
            {openingCheck ? "Opening your first evidence check" : "Saving your reason"}
          </p>
        </div>
      )}

      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-4">
          <Button
            type="submit"
            disabled={openingCheck || !holding || wizardState[key].trim().length < 5}
            loading={key === "answer2" && saving}
          >
            {key === "answer2"
              ? openingCheck
                ? "Opening evidence check"
                : saving
                  ? "Saving your reason"
                  : "Save reason"
              : "Continue"}
          </Button>
          <button
            type="button"
            onClick={handleSkip}
            disabled={saving || openingCheck}
            className="inline-flex items-center border border-border/60 bg-background/72 px-3 py-2 ui-label text-muted-foreground transition-colors hover:border-border hover:text-foreground disabled:opacity-40"
          >
            Skip for now
          </button>
        </div>
        {wizardState[key].trim().length < 10 && (
          <button
            type="button"
            onClick={handleDraftForMe}
            disabled={drafting || !holding}
            className="flex items-center gap-2 text-sm text-primary transition-colors hover:text-primary/80 disabled:opacity-50"
          >
            <span className="text-base leading-none">↳</span>
            {drafting ? "Drafting a starting point…" : "Help me write a first draft"}
          </button>
        )}
      </div>
    </form>
  );

  const holdingValueLabel = holding?.current_value
    ? formatCurrency(holding.current_value, holding.portfolio_currency ?? "GBP")
    : "Value unavailable";

  if (source === "next" && (!queryHoldingId || !holding || holding.holding_id !== queryHoldingId)) {
    return <main className="mx-auto my-10 max-w-xl space-y-3 px-6">
      {queryHoldingId && !error ? <p role="status">Loading your position…</p>
        : <p role="alert">{error || "Choose a position in your portfolio."}</p>}
      <Link href="/dashboard" className="text-primary underline">Back to portfolio</Link>
    </main>;
  }

  if (source === "research") {
    const busy = saving || openingCheck;
    const back = <Link className="text-sm text-primary underline-offset-4 hover:underline"
      href={`/research/${encodeURIComponent(stressTestTicker ?? "")}`}>Back to research</Link>;
    if (!research || !queryHoldingId || !matchesResearch) {
      const loading = research && queryHoldingId && !holding && !error;
      return <main className="mx-auto my-10 max-w-xl space-y-3 px-6">
        {loading ? <p role="status">Loading your position…</p>
          : <p role="alert">{error || "We couldn’t match these questions to this position. Reopen the report to select them again."}</p>}
        {back}
      </main>;
    }
    return <main className="mx-auto max-w-xl px-4 py-5 sm:py-10">
      <div className="mb-4 flex items-center justify-between gap-3">
        <span className="wordmark text-primary">penKeep</span>
        {!busy && back}
      </div>
      <form className="product-panel space-y-5 p-5 sm:p-7" onSubmit={event => { event.preventDefault(); void handleSave(); }}>
        <h1 className="type-title text-2xl">{holding?.name && holding.name !== research.ticker ? `${holding.name} (${research.ticker})` : research.ticker}</h1>
        <ResearchSummary questions={research.questions} />
        {(["answer1", "answer2"] as const).map(key => <div key={key} className="space-y-2">
          <label className="block font-medium" htmlFor={key}>{key === "answer1" ? profileContent.q1 : profileContent.q2}</label>
          <textarea id={key} rows={3} required minLength={5} disabled={busy} value={wizardState[key]}
            className="auth-input block h-auto resize-y py-3 leading-snug"
            onChange={event => setWizardState(previous => ({ ...previous, [key]: event.target.value }))}
            placeholder={key === "answer1" ? profileContent.q1Placeholder : profileContent.q2Placeholder} />
        </div>)}
        {profilePicker}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground" role="status">
            {openingCheck ? "Opening your first evidence check…" : saving ? "Saving your reason…" :
              "After you save, penKeep will check the evidence against what you wrote."}
          </p>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <Button type="submit" disabled={busy || wizardState.answer1.trim().length < 5 || wizardState.answer2.trim().length < 5}
              loading={busy}>Save reason</Button>
            {!busy && <Link href={editQuestionsHref(research)} className="text-sm text-primary underline-offset-4 hover:underline">Edit questions in the report</Link>}
          </div>
        </div>
      </form>
    </main>;
  }

  return (
    <div className="product-shell">
      <div className="product-main min-h-screen px-4 py-6 sm:px-8">
        <div className="mx-auto max-w-2xl space-y-8">
          <div className="flex items-center justify-between gap-4 py-3">
            <span className="wordmark text-primary">
              penKeep
            </span>
            <div className="flex items-center gap-4">
              <span className="ui-label text-muted-foreground tabular-nums">
                Step {currentStepIndex + 1} of {STEPS.length}
              </span>
              <div className="flex gap-1">
                {STEPS.map((item, index) => (
                  <div key={item} className={`h-1 w-6 ${index <= currentStepIndex ? "bg-primary" : "bg-border"}`} />
                ))}
              </div>
            </div>
          </div>

          <div className="space-y-5">
            <section className="min-w-0">
              <div className="product-panel border border-border/70 bg-card p-6 sm:p-8">
                {step === "QUESTION_1"
                    ? renderQuestion(
                        "answer1",
                        profileContent.q1,
                        profileContent.q1Placeholder,
                        () => goTo("QUESTION_2"),
                      )
                    : renderQuestion(
                        "answer2",
                        profileContent.q2,
                        profileContent.q2Placeholder,
                        handleSave,
                      )}
              </div>
            </section>


          </div>
        </div>
      </div>
    </div>
  );
}

export default function OnboardingPage() {
  return (
    <AuthGuard>
      <Suspense>
        <WizardInner />
      </Suspense>
    </AuthGuard>
  );
}

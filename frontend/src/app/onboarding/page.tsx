"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AuthGuard } from "@/components/layout/auth-guard";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { getErrorMessage } from "@/lib/errors";
import { formatCurrency } from "@/lib/utils";
import { readResearch, clearResearch, editQuestionsHref } from "@/lib/research-intent";
import { ResearchQuestions } from "@/components/research/research-questions";
import { reasonStarter } from "@/lib/following";
import Link from "next/link";
import {
  clearPendingStressTest,
  readPendingStressTest,
} from "@/lib/stress-test-intent";
import {
  EMPTY_WIZARD_STATE,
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

function loadState(): WizardState {
  if (typeof window === "undefined") return EMPTY_WIZARD_STATE;
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "{}") as Partial<WizardState>;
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

function saveState(state: WizardState) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {}
}

function clearState() {
  try {
    localStorage.removeItem(STORAGE_KEY);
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
  const storedState = loadState();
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
    source === "stress-test" ? "QUESTION_1" :
      research && resumedInitialState.answer1.trim() === reasonStarter(research.ticker, research.questions).trim()
        ? "QUESTION_1" : inferInitialStep(resumedInitialState));
  const [wizardState, setWizardState] = useState<WizardState>(resumedInitialState);
  const [holding, setHolding] = useState<HoldingContext | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [openingCheck, setOpeningCheck] = useState(false);

  const profileContent = PROFILE_CONTENT[wizardState.investorProfile];
  const currentStepIndex = STEPS.indexOf(step);

  useEffect(() => {
    if (source !== "research" || (research && holding?.ticker.toUpperCase() === research.ticker)) {
      saveState(wizardState);
    }
  }, [wizardState, source, research, holding]);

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
        }
      })
      .catch(() => null);
  }, []);

  useEffect(() => {
    if (wizardState.holdingId || source === "research") return;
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
    api
      .get<HoldingContext>(`/api/onboarding/context/${wizardState.holdingId}`)
      .then(setHolding)
      .catch((cause) => {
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
  }, [wizardState.holdingId, source]);

  const goTo = (nextStep: Step) => {
    setError("");
    setStep(nextStep);
  };

  const handleSkip = async () => {
    await api.post("/api/onboarding/skip").catch(() => null);
    clearState();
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
    if (wizardState.answer1.trim().length < 5 || wizardState.answer2.trim().length < 5) return;

    setSaving(true);
    setError("");
    try {
      const { thesis_id } = await api.post<{ thesis_id: string }>("/api/onboarding/synthesize", {
        holding_id: wizardState.holdingId,
        investor_profile: wizardState.investorProfile,
        question1: profileContent.q1,
        answer1: wizardState.answer1.trim(),
        question2: profileContent.q2,
        answer2: wizardState.answer2.trim(),
        complete_wizard: true,
        research: research ?? undefined,
      });
      clearState();
      if (research) clearResearch(research.ticker);
      else if (stressTestTicker) clearPendingStressTest(stressTestTicker);
      setOpeningCheck(true);
      const params = new URLSearchParams({ source: "onboarding", tab: "monitoring", first_check: thesis_id });
      router.replace(`/dashboard/positions/${encodeURIComponent(holding.ticker)}?${params}`);
    } catch (cause) {
      setOpeningCheck(false);
      if (!research && cause instanceof Error && cause.message === "Holding not found") {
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

      {research && <div>
        <ResearchQuestions questions={research.questions} />
        {key === "answer1" && !wizardState.answer1.trim() && (
          <Button type="button" className="mb-3 block" variant="outline" onClick={() =>
            setWizardState(previous => ({ ...previous, answer1: reasonStarter(research.ticker, research.questions) }))}>
            Start with these figures
          </Button>
        )}
        {!saving && !openingCheck && <Link href={editQuestionsHref(research)} className="text-sm text-primary underline">Edit questions in the report</Link>}
      </div>}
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
          {research && key === "answer2" && <Button type="button" variant="outline" disabled={saving || openingCheck} onClick={() => goTo("QUESTION_1")}>Back</Button>}
          <Button
            type="submit"
            disabled={openingCheck || !holding || wizardState[key].trim().length < 5 ||
              Boolean(research && key === "answer1" && wizardState.answer1.trim() === reasonStarter(research.ticker, research.questions).trim())}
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
        {!research && wizardState[key].trim().length < 10 && (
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

  if (source === "research" && (!research || !queryHoldingId || (holding && holding.ticker.toUpperCase() !== research.ticker))) {
    return <main className="product-panel mx-auto my-10 max-w-xl space-y-3 p-6">
      <p>We couldn’t match these questions to this position. Reopen the report to select them again.</p>
      <Link className="text-primary underline" href={`/research/${encodeURIComponent(stressTestTicker ?? "")}`}>Back to research</Link>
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

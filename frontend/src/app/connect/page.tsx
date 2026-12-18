"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import Link from "next/link";
import { clearResearch, editQuestionsHref, readResearch } from "@/lib/research-intent";
import { positionMonitoringHref } from "@/lib/position-links";
import { ResearchQuestions } from "@/components/research/research-questions";
import { api } from "@/lib/api";
import { getApiBaseUrl } from "@/lib/api-base";
import { AuthGuard } from "@/components/layout/auth-guard";
import { Navbar } from "@/components/layout/navbar";
import { Button } from "@/components/ui/button";
import { getErrorMessage } from "@/lib/errors";
import { TickerSearch } from "@/components/portfolio/ticker-search";
import type { BrokerConnection, Holding, Thesis } from "@/types";

type TabId = "csv" | "manual" | "broker";

const TABS: { id: TabId; label: string }[] = [
  { id: "manual", label: "Manual" },
  { id: "csv", label: "CSV" },
  { id: "broker", label: "Trading 212" },
];

const TAB_DETAILS = {
  csv: {
    formTitle: "Upload a CSV",
    formBody: "Use a Trading 212 export or a file with ticker, name, quantity and average cost per share.",
  },
  manual: {
    formTitle: "Position details",
    formBody: "Enter the shares you own and what you paid per share.",
  },
  broker: {
    formTitle: "Connect Trading 212",
    formBody: "Import holdings from your account. This won’t replace positions you’ve already added.",
  },
};

function Field({
  id,
  label,
  note,
  children,
}: {
  id?: string;
  label: string;
  note?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="ui-label text-muted-foreground block">
        {label}
      </label>
      {children}
      {note && <p className="font-sans text-xs text-muted-foreground/70 leading-relaxed">{note}</p>}
    </div>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <div className="border border-border/40 bg-muted/30 px-3 py-2.5">
      <p className="font-sans text-xs text-muted-foreground leading-relaxed">{children}</p>
    </div>
  );
}

const inputCls = "auth-input";

function ResearchSetup({ ticker, manualForm, next }: {
  ticker: string; manualForm: React.ReactNode; next: (id: string) => string;
}) {
  const router = useRouter();
  const [research] = useState(() => readResearch(ticker));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const { data, error, mutate } = useSWR(research ? ["research-position", ticker] : null, async () => {
    const [holdings, theses] = await Promise.all([
      api.get<Holding[]>("/api/portfolio/holdings"), api.get<Thesis[]>("/api/theses/current"),
    ]);
    const holding = holdings.find(h => h.ticker.toUpperCase() === ticker);
    return { holding, thesis: theses.find(t => t.holding_id === holding?.id) };
  }, { revalidateOnFocus: false, shouldRetryOnError: false, dedupingInterval: 0 });

  async function attachQuestions() {
    if (!research || !data?.holding || !data.thesis || saving) return;
    setSaving(true);
    setMessage("");
    try {
      await api.post(`/api/portfolio/holdings/${data.holding.id}/conviction-log`, {
        content: "Questions to revisit at the next review.", research,
      });
      clearResearch(ticker);
      router.replace(positionMonitoringHref(ticker));
    } catch (cause) {
      setMessage(getErrorMessage(cause, "We couldn't save your questions. Try again."));
      setSaving(false);
    }
  }

  return <section className="product-panel mx-auto max-w-xl space-y-4 p-5 sm:p-7">
    <h1 className="type-title text-3xl">Your {ticker} research</h1>
    {!research ? <p>This draft expired or was opened in a different tab. Select your questions again.</p>
      : <>
        <ResearchQuestions questions={research.questions} />
        {error ? <Button variant="outline" onClick={() => void mutate()}>Retry portfolio lookup</Button>
          : !data ? <p role="status">Checking your portfolio…</p>
          : data.thesis ? <>
            <h2 className="text-sm font-medium">Your current reason</h2>
            <p className="text-sm text-muted-foreground">{data.thesis.why_own_it}</p>
            <p className="text-sm">Save these questions in Monitoring and History without changing your reason.</p>
            <Button loading={saving} onClick={attachQuestions}>Save questions</Button>
            {message && <p role="alert" className="text-sm text-destructive">{message}</p>}
          </> : data.holding ? <Button onClick={() => router.push(next(data.holding!.id))}>Write my reason for owning {ticker}</Button>
          : manualForm}
      </>}
    <Link href={research ? editQuestionsHref(research) : `/research/${encodeURIComponent(ticker)}`} className="block text-sm text-primary underline">
      {research ? "Edit questions in the report" : "Back to the report"}
    </Link>
  </section>;
}

function ConnectPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [tab, setTab] = useState<TabId>("manual");

  // When reached from the dashboard/settings ("add another source") rather than
  // first-run onboarding, return the user where they came from instead of
  // dropping them back into the onboarding flow.
  const returnTo = searchParams.get("return");
  const entrySource = searchParams.get("source");
  const stressTestTicker = searchParams.get("ticker")?.trim().toUpperCase() || null;
  const addingMore = returnTo === "dashboard" || returnTo === "settings";
  const isStressTestFlow = entrySource === "stress-test" && Boolean(stressTestTicker);
  const isResearchFlow = entrySource === "research" && Boolean(stressTestTicker);
  const afterImport = (holdingId?: string) =>
    (isStressTestFlow || isResearchFlow) && holdingId
      ? `/onboarding?source=${entrySource}&holding_id=${encodeURIComponent(holdingId)}&ticker=${encodeURIComponent(stressTestTicker!)}`
      : returnTo === "dashboard" ? "/dashboard"
      : returnTo === "settings" ? "/settings"
        : "/onboarding?source=import";

  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [brokerError, setBrokerError] = useState("");
  const [brokerLoading, setBrokerLoading] = useState(false);

  const [ticker, setTicker] = useState(stressTestTicker ?? "");
  const [name, setName] = useState(stressTestTicker ?? "");
  const [quantity, setQuantity] = useState("");
  const [avgCost, setAvgCost] = useState("");
  const [manualError, setManualError] = useState("");
  const [manualLoading, setManualLoading] = useState(false);

  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvError, setCsvError] = useState("");
  const [csvLoading, setCsvLoading] = useState(false);
  const [csvResult, setCsvResult] = useState("");
  const activeTab = isStressTestFlow && tab === "manual"
    ? {
        formTitle: `Add ${stressTestTicker} to your record`,
        formBody: "Use the real share count and average cost. You can connect the rest of your portfolio later.",
      }
    : TAB_DETAILS[tab];

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setBrokerError("");
    setBrokerLoading(true);
    try {
      const conn = await api.post<BrokerConnection>("/api/portfolio/connect", {
        broker_type: "trading212",
        api_key: apiKey.trim(),
        api_secret: apiSecret.trim() || undefined,
      });
      await api.post(`/api/portfolio/sync/${conn.id}`);
      router.push(afterImport());
    } catch (error: unknown) {
      setBrokerError(getErrorMessage(error, "Failed to connect"));
    } finally {
      setBrokerLoading(false);
    }
  };

  const handleManual = async (e: React.FormEvent) => {
    e.preventDefault();
    setManualError("");
    setManualLoading(true);
    try {
      const holding = await api.post<Holding>("/api/portfolio/holdings", {
        ticker: isResearchFlow ? stressTestTicker : ticker.toUpperCase(),
        name: isResearchFlow ? stressTestTicker : name,
        quantity: parseFloat(quantity),
        average_cost_basis: parseFloat(avgCost),
      });
      setTicker("");
      setName("");
      setQuantity("");
      setAvgCost("");
      router.push(afterImport(holding.id));
    } catch (error: unknown) {
      setManualError(getErrorMessage(error, "Failed to add holding"));
    } finally {
      setManualLoading(false);
    }
  };

  const handleCsvUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!csvFile) return;
    setCsvError("");
    setCsvResult("");
    setCsvLoading(true);
    try {
      const formData = new FormData();
      formData.append("file", csvFile);
      const res = await fetch(`${getApiBaseUrl()}/api/portfolio/upload-csv`, {
        method: "POST",
        credentials: "include",
        body: formData,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Upload failed: ${res.status}`);
      }
      const holdings: Holding[] = await res.json();
      setCsvResult(`Imported ${holdings.length} holding${holdings.length !== 1 ? "s" : ""} successfully.`);
      setTimeout(() => router.push(afterImport()), 1500);
    } catch (error: unknown) {
      setCsvError(getErrorMessage(error, "CSV upload failed"));
    } finally {
      setCsvLoading(false);
    }
  };

  const manualForm = (
    <form onSubmit={handleManual} className="space-y-4">
      {isResearchFlow ? <p className="text-sm">If you own {stressTestTicker}, add your shares and average cost. Next, write why you own it and what would change your mind.</p> : <>
      <div className="space-y-2">
        <p className="ui-label text-muted-foreground">
          {activeTab.formTitle}
        </p>
        <p className="font-sans text-sm leading-relaxed text-muted-foreground">
          {activeTab.formBody}
        </p>
      </div>
      <Field label="Stock" note="Search by name or ticker.">
        <TickerSearch
          value={ticker}
          onChange={(nextTicker) => {
            setTicker(nextTicker);
            setName("");
          }}
          onSelect={(t, n) => { setTicker(t); setName(n); }}
        />
        {name && <p className="font-sans text-xs text-muted-foreground mt-1">{name}</p>}
      </Field>
      </>}
      <div className="grid grid-cols-2 gap-4">
        <Field id="quantity" label="Shares">
          <input
            id="quantity"
            type="number"
            step="any"
            min="0.000001"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            required
            placeholder="12"
            className={inputCls}
          />
        </Field>
        <Field id="avgCost" label="Average cost">
          <input
            id="avgCost"
            type="number"
            step="any"
            min="0.000001"
            value={avgCost}
            onChange={(e) => setAvgCost(e.target.value)}
            required
            placeholder="187.40"
            className={inputCls}
          />
        </Field>
      </div>
      {manualError && <p className="font-sans text-sm text-destructive" role="alert">{manualError}</p>}
      <Button type="submit" loading={manualLoading} disabled={!ticker || !quantity || !avgCost}>
        <span className="ui-label">
          {isStressTestFlow || isResearchFlow ? `Continue with ${stressTestTicker}` : "Add holding"}
        </span>
      </Button>
    </form>
  );

  return (
    <AuthGuard>
      <Navbar />
      <main className="mx-auto max-w-2xl px-4 pt-10 pb-28 sm:px-8 md:pb-12">
        {isResearchFlow && stressTestTicker
          ? <ResearchSetup key={stressTestTicker} ticker={stressTestTicker} manualForm={manualForm} next={afterImport} />
          : <section className="space-y-6">
            <header>
              <h1 className="type-title text-3xl sm:text-4xl">
                {isStressTestFlow ? `Add ${stressTestTicker}` : addingMore ? "Add holdings" : "Set up your portfolio"}
              </h1>
              <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                {isStressTestFlow
                  ? "We saved your analysis. Next you can review your reason for owning this stock."
                  : addingMore
                    ? "Your existing holdings will stay in your portfolio."
                    : "Start with one stock or import your portfolio. We’ll ask why you own your largest holding next."}
              </p>
            </header>
            {!isStressTestFlow && <div className="rounded-lg bg-muted p-1">
              <div className="grid grid-cols-3 gap-1">
                {TABS.map((t) => (
                  <button
                    key={t.id}
                    onClick={() => setTab(t.id)}
                    aria-pressed={tab === t.id}
                    className={`rounded-md px-1 py-3 text-center transition-colors ${
                      tab === t.id
                        ? "bg-card text-primary shadow-sm"
                        : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
                    }`}
                  >
                    <p className="ui-label">{t.label}</p>
                  </button>
                ))}
              </div>
            </div>}

            <div className="product-panel p-5 sm:p-6">
              {tab === "csv" && (
                <form onSubmit={handleCsvUpload} className="space-y-4">
                  <div className="space-y-2">
                    <p className="ui-label text-muted-foreground">
                      {activeTab.formTitle}
                    </p>
                    <p className="font-sans text-sm leading-relaxed text-muted-foreground">
                      {activeTab.formBody}
                    </p>
                  </div>
                  <Field id="csvFile" label="CSV file" note="Trading 212 transaction export or a file with columns: ticker, name, quantity, average_cost_basis.">
                    <input
                      id="csvFile"
                      type="file"
                      accept=".csv"
                      onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
                      required
                      className={inputCls}
                    />
                  </Field>
                  {csvError && <p className="font-sans text-sm text-destructive" role="alert">{csvError}</p>}
                  {csvResult && <p className="font-sans text-sm text-emerald-600">{csvResult}</p>}
                  <Button type="submit" loading={csvLoading} disabled={!csvFile}>
                    <span className="ui-label">Upload & Import</span>
                  </Button>
                </form>
              )}

              {tab === "manual" && manualForm}

              {tab === "broker" && (
                <form onSubmit={handleConnect} className="space-y-4">
                  <div className="space-y-2">
                    <p className="ui-label text-muted-foreground">
                      {activeTab.formTitle}
                    </p>
                    <p className="font-sans text-sm leading-relaxed text-muted-foreground">
                      {activeTab.formBody}
                    </p>
                  </div>
                  <Field id="apiKey" label="API Key">
                    <input
                      id="apiKey"
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      required
                      className={inputCls}
                    />
                  </Field>
                  <Field id="apiSecret" label="Secret Key" note="Leave blank if Trading 212 only gave you one key.">
                    <input
                      id="apiSecret"
                      type="password"
                      value={apiSecret}
                      onChange={(e) => setApiSecret(e.target.value)}
                      className={inputCls}
                    />
                  </Field>
                  <Note>
                    Generate credentials in Trading 212 Settings → API. When generating, leave the IP restriction off.
                  </Note>
                  {brokerError && <p className="font-sans text-sm text-destructive" role="alert">{brokerError}</p>}
                  <Button type="submit" loading={brokerLoading}>
                    <span className="ui-label">Connect & Sync</span>
                  </Button>
                </form>
              )}
            </div>
          </section>}
      </main>
    </AuthGuard>
  );
}

export default function ConnectPage() {
  return (
    <Suspense fallback={null}>
      <ConnectPageInner />
    </Suspense>
  );
}

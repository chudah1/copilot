"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { AppShell } from "@/components/layout/app-shell";
import { IdeaEmailChoice, ideaEmail, useResearchPreferences } from "@/components/research/idea-email";
import { UsagePreferences } from "@/components/usage-choice";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { PortfolioSummary, UserPreferences } from "@/types";

const PORTFOLIO_CURRENCIES = [
  ["GBP", "British pound"],
  ["USD", "US dollar"],
  ["EUR", "Euro"],
  ["CAD", "Canadian dollar"],
  ["AUD", "Australian dollar"],
  ["NZD", "New Zealand dollar"],
  ["CHF", "Swiss franc"],
  ["JPY", "Japanese yen"],
  ["SGD", "Singapore dollar"],
  ["HKD", "Hong Kong dollar"],
  ["INR", "Indian rupee"],
  ["NGN", "Nigerian naira"],
  ["GHS", "Ghanaian cedi"],
  ["ZAR", "South African rand"],
  ["AED", "UAE dirham"],
  ["SAR", "Saudi riyal"],
  ["KES", "Kenyan shilling"],
  ["CNY", "Chinese yuan"],
  ["KRW", "South Korean won"],
  ["IDR", "Indonesian rupiah"],
  ["MYR", "Malaysian ringgit"],
  ["PHP", "Philippine peso"],
  ["THB", "Thai baht"],
  ["SEK", "Swedish krona"],
  ["NOK", "Norwegian krone"],
  ["DKK", "Danish krone"],
  ["PLN", "Polish złoty"],
  ["CZK", "Czech koruna"],
  ["HUF", "Hungarian forint"],
  ["RON", "Romanian leu"],
  ["ISK", "Icelandic króna"],
  ["TRY", "Turkish lira"],
  ["ILS", "Israeli new shekel"],
  ["BRL", "Brazilian real"],
  ["MXN", "Mexican peso"],
] as const;

function Toggle({
  checked,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
}) {
  const id = label.toLowerCase().replace(/\s+/g, "-");
  return (
    <button type="button" role="switch" aria-checked={checked} aria-labelledby={id}
      aria-describedby={description ? id + "-help" : undefined} onClick={() => onChange(!checked)}
      className="flex w-full cursor-pointer items-center justify-between gap-6 border-b border-border/60 py-4 text-left first:pt-0 last:border-0 last:pb-0">
      <span className="flex-1">
        <span id={id} className="block text-base font-medium">{label}</span>
        {description && <span id={id + "-help"} className="mt-1 block text-sm leading-relaxed text-muted-foreground">{description}</span>}
      </span>
      <span className={`inline-flex h-6 w-11 shrink-0 items-center rounded-full p-1 transition-colors ${checked ? "bg-primary" : "bg-[#919287]"}`}>
        <span className={`size-4 rounded-full bg-white transition-transform ${checked ? "translate-x-5" : ""}`} />
      </span>
    </button>
  );
}

function Section({ label, children, disabled, id }: { label: string; children: React.ReactNode; disabled?: boolean; id?: string }) {
  return (
    <section id={id} inert={disabled} className={`grid scroll-mt-28 gap-4 border-t border-border py-8 sm:grid-cols-[30%_1fr] sm:gap-8 ${disabled ? "opacity-60" : ""}`}>
      <h2 className="text-lg font-semibold tracking-tight">{label}</h2>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export default function SettingsPage() {
  const { data, error: loadError, mutate, isValidating } = useResearchPreferences();
  const [edits, setEdits] = useState<Partial<UserPreferences>>({});
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const loaded = !!data;
  const [error, setError] = useState("");

  useEffect(() => {
    api.get<PortfolioSummary>("/api/portfolio/summary").then(setSummary).catch(() => null);
  }, []);

  // Email links can land before the account settings and their anchors exist.
  useEffect(() => {
    if (!loaded || !window.location.hash) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, [loaded]);

  if (!data) return <AppShell>
    <div className="mx-auto max-w-4xl px-5 py-8 sm:px-8">
      <h1 className="mb-7 type-title text-3xl sm:text-4xl">Settings</h1>
      {loadError ? <p role="alert">Couldn’t load your preferences.{" "}
        <button type="button" className="underline" disabled={isValidating} onClick={() => void mutate()}>Retry</button>
      </p> : <p role="status">Loading settings…</p>}
    </div>
  </AppShell>;
  const prefs = { ...data, idea_email: ideaEmail(data), ...edits };

  const set = <K extends keyof UserPreferences>(key: K, value: UserPreferences[K]) => {
    if (saving) return;
    setSaved(false);
    setEdits(previous => ({ ...previous, [key]: value }));
  };

  const handleSave = async () => {
    setSaving(true);
    setError("");
    try {
      // Never overwrite a choice made elsewhere in Research or Stories.
      await mutate(() => api.put<UserPreferences>("/api/settings", edits), { revalidate: false });
      setEdits({});
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch {
      setError("Couldn’t save your preferences. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <AppShell>
      <div className="mx-auto max-w-4xl px-5 py-8 sm:px-8">
        <h1 className="mb-7 type-title text-3xl sm:text-4xl">Settings</h1>

        <Section label="Name">
          <div className="space-y-3">
            <input
              type="text"
              value={prefs.display_name ?? ""}
              onChange={(e) => set("display_name", e.target.value)}
              aria-label="Name" placeholder="First name or nickname"
              maxLength={40}
              className="flex h-11 w-full sm:w-72 rounded-md border border-input bg-card px-3 py-2 text-base text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
            <p className="max-w-xl font-sans text-xs leading-relaxed text-muted-foreground">
              Shown above your portfolio value. Leave blank to hide your name.
            </p>
          </div>
        </Section>

        {/* Portfolio sources */}
        <Section label="Portfolio">
          <div className="space-y-2 text-sm leading-relaxed">
            {summary && <>
              <p>{summary.holdings_count} positions · {summary.theses_active} written reasons</p>
              {!!summary.holdings_count && <p className="text-muted-foreground">{summary.monitoring_message}</p>}
              {!!summary.holdings_count && !summary.monitoring_ready && <Link href="/onboarding" className="mr-5 inline-block text-primary underline underline-offset-4">Review your reasons</Link>}
            </>}
            <Link href="/connect?return=settings" className="inline-block text-primary underline underline-offset-4">Add holdings</Link>
          </div>
        </Section>

        <Section label="Display currency">
          <div className="space-y-3">
            <Select
              value={prefs.portfolio_currency}
              onValueChange={(v) => v && set("portfolio_currency", v)}
            >
              <SelectTrigger aria-label="Display currency" className="w-full sm:w-72">
                <SelectValue>{PORTFOLIO_CURRENCIES.find(([code]) => code === prefs.portfolio_currency)?.join(" · ") ?? prefs.portfolio_currency}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {PORTFOLIO_CURRENCIES.map(([code, name]) => (
                  <SelectItem key={code} value={code}>
                    {code} · {name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="max-w-xl font-sans text-xs leading-relaxed text-muted-foreground">
              Portfolio totals, position values, and gains will use this currency. Share prices stay in each holding&apos;s trading currency.
            </p>
          </div>
        </Section>

        <Section id="digest-schedule" label="Email">
          <Toggle
            checked={prefs.email_enabled}
            onChange={(v) => set("email_enabled", v)}
            label="Email updates"
            description="Digests, alerts, and onboarding mail."
          />
        </Section>

        {/* Digest schedule */}
        <Section label="Digest schedule" disabled={!prefs.email_enabled}>
          <div className="space-y-4">
            <div className="space-y-2">
              <p className="ui-label text-muted-foreground">Frequency</p>
              <Select
                value={prefs.digest_frequency}
                onValueChange={(v) => v && set("digest_frequency", v)}
              >
                <SelectTrigger aria-label="Digest frequency" className="w-full sm:w-52">
                  <SelectValue>{prefs.digest_frequency === "none" ? "Disabled" : prefs.digest_frequency[0].toUpperCase() + prefs.digest_frequency.slice(1)}</SelectValue>
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="weekly">Weekly</SelectItem>
                  <SelectItem value="fortnightly">Fortnightly</SelectItem>
                  <SelectItem value="monthly">Monthly</SelectItem>
                  <SelectItem value="none">Disabled</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {prefs.digest_frequency !== "none" && (
              <p className="text-xs text-muted-foreground">Scheduled digests go out on Sundays.</p>
            )}
          </div>
        </Section>

        <div id="following-emails" className="scroll-mt-28">
          <Section label="Companies you follow" disabled={!prefs.email_enabled}>
            <Toggle checked={prefs.following_alerts} onChange={v => set("following_alerts", v)}
              label="Email when company figures change"
              description="One email after the daily check if a figure changes or a new reporting period is available." />
            <Toggle checked={prefs.following_digest} onChange={v => set("following_digest", v)}
              label="Include companies in my digest"
              description={prefs.digest_frequency === "none" ? "Choose a digest frequency above to receive this by email." : "Include company updates and a related story when available."} />
          </Section>
          {!prefs.email_enabled && <p className="mt-2 text-sm">Turn on email updates above to receive company emails.</p>}
        </div>

        <Section id="idea-emails" label="Ideas you follow">
          <IdeaEmailChoice prefs={prefs} value={prefs.idea_email} onChange={v => set("idea_email", v)} disabled={saving} />
        </Section>

        {/* Alert toggles */}
        <Section label="Alerts" disabled={!prefs.email_enabled}>
          <Toggle
            checked={prefs.earnings_alerts}
            onChange={(v) => set("earnings_alerts", v)}
            label="Earnings alerts"
            description="Before results, plus a next-morning thesis check."
          />
          <Toggle
            checked={prefs.quarterly_review_reminders}
            onChange={(v) => set("quarterly_review_reminders", v)}
            label="Quarterly review reminders"
            description="Reminder to revisit each position each quarter."
          />
        </Section>

        {/* Monitoring sensitivity */}
        <Section label="Monitoring sensitivity">
          <div className="space-y-2">
            <Select
              value={prefs.notification_sensitivity}
              onValueChange={(v) => v && set("notification_sensitivity", v)}
            >
              <SelectTrigger aria-label="Monitoring sensitivity" className="w-full sm:w-64">
                <SelectValue>{prefs.notification_sensitivity === "all" ? "Warnings and thesis breaks" : "Thesis breaks only"}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Warnings and thesis breaks</SelectItem>
                <SelectItem value="thesis_breaking_only">Thesis breaks only</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </Section>

        <UsagePreferences settings />

        <div className="sticky bottom-20 flex items-center justify-end gap-4 border-t border-border bg-background py-4 md:bottom-0">
          {loadError && <p role="alert" className="text-sm text-destructive">Couldn’t load your preferences.{" "}
            <button type="button" className="underline" disabled={isValidating} onClick={() => void mutate()}>Retry</button>
          </p>}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <button onClick={handleSave} disabled={saving || !!loadError || !Object.keys(edits).length} aria-live="polite"
            className="rounded-md bg-primary px-6 py-3 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50">
            {saving ? "Saving…" : saved ? "Saved" : "Save"}
          </button>
        </div>
      </div>
    </AppShell>
  );
}

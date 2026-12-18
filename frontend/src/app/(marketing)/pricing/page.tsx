import Link from "next/link";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { InfoTip } from "@/components/ui/info-tip";
import { FoundingForm } from "../../_mkt/founding-form";
import { Check } from "lucide-react";

const FREE_FEATURES = [
  { label: "Write and monitor up to 5 positions" },
  { label: "Original reasons, evidence and decisions kept together" },
  { label: "Earnings, filings, news and insider trades checked" },
  {
    label: "Health score for each written reason",
    info: "A 0–100 summary of how recent evidence compares with the reason you wrote. It is not a prediction or recommendation.",
  },
  { label: "Sunday digest email" },
  { label: "12 months of decision history" },
];

const PREMIUM_FEATURES = [
  { label: "Unlimited monitored positions" },
  {
    label: "Read-only broker connection",
    info: "Imports your current positions so you do not have to enter them by hand. penKeep cannot place trades or move money.",
  },
  {
    label: "Counter-thesis assistant",
    info: "Builds the strongest argument against owning a stock, then turns the main risks into conditions you can check later.",
  },
  { label: "Full decision history with no time limit" },
  {
    label: "Outcome follow-ups after your decisions",
    info: "Returns to an earlier hold, trim or exit decision and records what happened afterward.",
  },
  { label: "Reminder before earnings and review afterward" },
  {
    label: "Quarterly review of your decision patterns",
    info: "Shows which warnings you acted on, which you dismissed, and how those decisions later worked out.",
  },
  { label: "Everything in Free" },
];

function Features({ items }: { items: { label: string; info?: string }[] }) {
  return (
    <ul className="space-y-3.5 border-t pt-6 text-[15px]">
      {items.map(({ label, info }) => (
        <li key={label} className="flex items-start gap-3">
          <Check size={16} className="mt-1 shrink-0 text-primary" aria-hidden />
          <span className="flex flex-1 justify-between gap-2">{label}{info && <InfoTip label={label} align="center">{info}</InfoTip>}</span>
        </li>
      ))}
    </ul>
  );
}

export default function PricingPage() {
  return (
    <main className="mx-auto max-w-5xl px-5 py-12 sm:px-8 sm:py-16">
      <h1 className="font-display text-5xl font-medium tracking-tight sm:text-6xl">Pricing</h1>
      <p className="mt-3 max-w-2xl text-lg leading-relaxed text-muted-foreground">
        Research companies for free. Choose a plan based on how many investments you want to track.
      </p>
      <div className="mt-9 grid items-start gap-6 md:grid-cols-2">
        <section className="product-panel space-y-6 p-6 sm:p-8">
          <h2 className="text-lg font-medium">Free</h2>
          <p className="type-title text-4xl">£0</p>
          <Features items={FREE_FEATURES} />
          <Link href="/register" className="flex min-h-12 items-center justify-center rounded-md border border-primary font-medium text-primary hover:bg-muted">
            {REGISTRATION_OPEN ? "Create free account" : "Join the waitlist"}
          </Link>
        </section>
        <section className="product-panel space-y-6 border-primary/40 p-6 sm:p-8">
          <h2 className="text-lg font-medium text-primary">Founding membership</h2>
          <p className="type-title text-4xl">£99 <span className="text-base font-normal tracking-normal text-muted-foreground">per year</span></p>
          <Features items={PREMIUM_FEATURES} />
          <FoundingForm />
        </section>
      </div>
      <p className="mt-10 max-w-2xl text-sm leading-relaxed text-muted-foreground">
        penKeep is a research and journaling tool, not an investment advisor or broker-dealer.
        A health score compares evidence with your written reason. It doesn’t predict returns or tell you to trade.
      </p>
      <Link className="mt-5 inline-block font-medium text-primary hover:underline" href="/faq">Read the FAQ →</Link>
    </main>
  );
}

import Link from "next/link";
import { Plus } from "lucide-react";

const FAQS = [
  {
    cat: "The product",
    items: [
      ["Will penKeep tell me what to buy?",
        "No. penKeep shows you what you wrote, what changed, and what you decided afterward. It does not tell you what to do."],
      ["How is this different from a news alert or an AI investing chat?",
        "A news alert tells you what happened. An AI chat answers the question you ask today. penKeep keeps the notes you wrote before the event and puts them beside the decision you made afterward."],
      ["What if I'm a complete beginner?",
        "The counter-thesis gives you the strongest argument against a stock and names risks you can check later. penKeep is not a stock-picking course; you still need to make the investment decision."],
      ["What stocks does it support?",
        "Major listings on US (NYSE, NASDAQ), UK (LSE), and major European exchanges at launch. Crypto, options, and ETFs are not in scope for v1."],
    ],
  },
  {
    cat: "Signals & alerts",
    items: [
      ["What kinds of signals do you watch?",
        "A signal is a specific fact penKeep checks for you. Examples include revenue growth, management guidance, customer demand, major news, regulatory filings, insider trades and unusually large price moves."],
      ["How often will I hear from you?",
        "You can get a weekly digest without owning shares. In Settings, choose how often it arrives and whether to include companies you follow. For ideas, choose in-app updates, an email when figures change, or changes in your digest. If you only follow ideas, we skip the email when nothing changes. You can still preview a digest with email paused."],
      ["What if a signal is wrong?",
        "Every item has a source you can open. If it does not relate to your written reason, choose “Remove from this case.” It will no longer count against that case."],
      ["Do you predict prices?",
        "No. Price is one signal among many, and we treat it as evidence, not as a recommendation."],
    ],
  },
  {
    cat: "Connections & data",
    items: [
      ["Will it connect to my broker?",
        "Only if you choose to connect it. We can import your current positions, but we can’t place trades or move money."],
      ["Which brokers are supported?",
        "You can connect Trading 212 or upload a CSV. If you upload a transaction history, we use buys and sells to calculate what you still own."],
      ["How do I get a copy of my data or delete my account?",
        "Email privacy@penkeep.io from the address you used to sign up. Tell us whether you want a copy of your data or want us to delete your account."],
    ],
  },
  {
    cat: "Money",
    items: [
      ["How do you make money?",
        "Subscription. The free tier lets you write and monitor up to 5 positions. Founding Membership is £99 per year and adds unlimited positions, read-only broker connections, full history, outcome follow-ups, and the counter-thesis assistant."],
      ["Will there ever be ads?",
        "No. Showing you a sponsored \"hot stock\" would break the whole product."],
      ["Are you regulated?",
        "penKeep is a research and journaling tool, not an investment advisor or broker-dealer. Nothing in the app is a recommendation. We're set up that way on purpose."],
    ],
  },
] as const;

export default function FAQPage() {
  return (
    <main className="mx-auto max-w-3xl px-5 py-14 sm:px-8 sm:py-20">
      <h1 className="font-display text-5xl font-medium tracking-tight sm:text-6xl">Frequently asked questions</h1>
      {FAQS.map(({ cat, items }) => (
        <section key={cat} className="mt-12">
          <h2 className="mb-3 text-xl font-semibold tracking-tight">{cat}</h2>
          <div className="divide-y border-y">
            {items.map(([q, a]) => (
              <details key={q} className="group">
                <summary className="flex list-none items-center justify-between gap-5 py-5 font-medium hover:text-primary">
                  {q}<Plus aria-hidden size={18} className="shrink-0 group-open:rotate-45" />
                </summary>
                <p className="pb-6 leading-7 text-muted-foreground sm:pr-10">{a}</p>
              </details>
            ))}
          </div>
        </section>
      ))}
      <p className="my-10">Still have a question? <a className="text-primary underline" href="mailto:hi@penkeep.io">Email us</a>.</p>
      <Link href="/research" className="font-medium text-primary hover:underline">Research a company →</Link>
    </main>
  );
}

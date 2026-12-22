import Link from "next/link";

const sections = [
  {
    title: "What penKeep stores",
    items: [
      ["Portfolio", "Your holdings and their sizes help us match company updates to your investments."],
      ["Notes", "Your reasons and decisions belong to your account. We don’t sell your notes."],
      ["Account", "We store your sign-in details and preferences for alerts and digests."],
    ],
  },
  {
    title: "Broker access",
    items: [
      ["Trading 212", "The read-only connection imports current positions. penKeep can’t place trades or move your money."],
      ["CSV imports", "If you upload a transaction history, we use buys and sells to work out what you still own."],
      ["Security", "We encrypt your broker API key before storing it."],
      ["Payments", "A separate payment processor handles billing. We don’t store your bank or card details."],
    ],
  },
  {
    title: "Your data",
    items: [
      ["Export", "Contact us for a copy of your data. Self-service export isn’t available yet."],
      ["Delete your account", "Email us from the address you used to sign up to request deletion."],
    ],
  },
] as const;

export default function SecurityPage() {
  return (
    <main className="mx-auto max-w-3xl px-5 py-14 sm:px-8 sm:py-20">
      <h1 className="font-display text-5xl font-medium tracking-tight sm:text-6xl">Security and privacy</h1>
      {sections.map(({ title, items }) => (
        <section key={title} className="mt-12">
          <h2 className="mb-3 text-xl font-semibold tracking-tight">{title}</h2>
          <dl className="divide-y border-y">
            {items.map(([label, body]) => (
              <div key={label} className="grid gap-2 py-5 sm:grid-cols-[11rem_1fr] sm:gap-6">
                <dt className="font-medium">{label}</dt>
                <dd className="leading-relaxed text-muted-foreground">{body}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
      <div className="mt-9 space-y-3 text-sm">
        <p><Link href="/privacy" className="text-primary underline">Read our privacy policy</Link></p>
        <p>Data requests: <a className="text-primary underline" href="mailto:privacy@penkeep.io">privacy@penkeep.io</a></p>
        <p>Report a security issue: <a className="text-primary underline" href="mailto:security@penkeep.io">security@penkeep.io</a></p>
      </div>
    </main>
  );
}

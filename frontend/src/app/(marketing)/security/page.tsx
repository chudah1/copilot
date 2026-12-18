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
      ["Read-only connection", "We read your current positions, not your trade history. penKeep can’t place trades or move your money."],
      ["Security", "Broker API keys are encrypted at rest. Connections use TLS. We restrict production data access to the engineers who need it."],
      ["Payments", "A separate payment processor handles billing. We don’t store your bank or card details."],
    ],
  },
  {
    title: "Your data",
    items: [
      ["Export", "Contact us for a copy of your data. Self-service export isn’t available yet."],
      ["Delete your account", "Email us to delete your account and data. We’ll confirm within 7 days."],
      ["Subject access requests", "We reply within 14 days, free of charge."],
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
        <p>Data requests: <a className="text-primary underline" href="mailto:privacy@penkeep.io">privacy@penkeep.io</a></p>
        <p>Report a security issue: <a className="text-primary underline" href="mailto:security@penkeep.io">security@penkeep.io</a></p>
      </div>
    </main>
  );
}

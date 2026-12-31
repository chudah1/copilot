import type { ReactNode } from "react";
import Link from "next/link";
import { UsagePreferences } from "@/components/usage-choice";

export const metadata = {
  title: "Privacy policy · penKeep",
  description: "What penKeep saves, who processes it and how to change your usage preferences or request a copy of your data.",
};

const link = "text-primary underline underline-offset-4";

function Section({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  return (
    <section id={id} className="grid scroll-mt-24 gap-3 border-t py-8 sm:grid-cols-[12rem_1fr] sm:gap-8">
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      <div className="space-y-4 leading-relaxed text-muted-foreground">{children}</div>
    </section>
  );
}

export default function PrivacyPage() {
  return (
    <main className="mx-auto max-w-4xl px-5 py-12 sm:px-8 sm:py-16">
      <header className="mb-10 max-w-2xl">
        <h1 className="font-display text-5xl font-medium tracking-tight sm:text-6xl">Privacy policy</h1>
        <p className="mt-3 text-sm text-muted-foreground">Updated 28 December 2026</p>
        <p className="mt-6 text-lg leading-relaxed">
          You can read company reports without an account. If you follow a company or save a note,
          penKeep keeps it with your account so you can come back to it.
        </p>
        <p className="mt-4">
          Questions or data requests? Email <a className={link} href="mailto:privacy@penkeep.io">privacy@penkeep.io</a>.
        </p>
      </header>

      <Section title="Usage preferences" id="usage">
        <p>
          If you allow it, we count visits, reports opened, signups, follows, saved reasons and return visits.
          In weeks 1, 2 and 4, we count whether you come back to compare companies, review an update or record a decision.
          We distinguish checks that show a change, no change or missing data. We also count completed follow-ups.
          We group these counts by the investing style you select during setup, if you choose one.
          We also measure how long it takes to open a first report or follow a company.
          Declining won’t change what you can do in penKeep.
        </p>
        <UsagePreferences inline />
        <p>
          We remember your choice in this browser for 90 days. If you agree, we use a random browser ID.
          The usage records don’t contain your account ID, name, email, tickers, questions, notes or the decisions you made.
          We log timings separately, without the browser ID.
        </p>
        <p>
          You can change your choice here or in Settings. Declining stops future measurement.
          We also respect Do Not Track and Global Privacy Control.
        </p>
      </Section>

      <Section title="Your account">
        <p>
          We use your email, a password hash or a Google sign-in ID, and sign-in times to manage access.
          We keep the time you last had penKeep open in an active tab so we don’t send you a reminder while you’re using it.
          This is separate from optional usage measurement.
          If you join the waitlist, we use your email to confirm your place and let you know when you can join.
        </p>
        <p>
          We save the companies you follow, holdings you add, questions, notes and decisions.
          When you save a research idea, your question, the answer and any source links stay in Research until you remove them.
          If you follow an idea, we keep the figures you select and your last comparison until you stop following it.
          You can save one private note about what to check next. Editing it replaces the previous note.
          We don’t put that note in emails, usage records or AI prompts.
          We use these records to show your history and check for changes in company filings.
          Your preferences tell us which alerts, reminders and digests to send.
        </p>
      </Section>

      <Section title="Portfolio imports">
        <p>
          Connecting Trading 212 is optional. We encrypt the API key and use it to read your current positions.
          If you upload a CSV of transactions, we use buys and sells to calculate your holdings.
          penKeep can’t trade or transfer money. <Link className={link} href="/security">More about security</Link>
        </p>
      </Section>

      <Section title="Who processes data">
        <p>
          To explore an idea, summarise research or check your reasoning, we may send company names, tickers,
          relevant questions, investment reasons and public evidence to OpenAI, Anthropic or Google.
          For questions about recent events, OpenAI may search the web for relevant sources.
          Leave personal details and account numbers out of your notes and questions.
        </p>
        <p>
          Hosting and database providers run penKeep. Resend receives your email address and the content
          of messages we send, including password resets and personalised digests.
          Google handles Google sign-in. If you pay through Stripe, Stripe handles your payment details.
          These providers may process data outside your country.
        </p>
      </Section>

      <Section title="Your browser">
        <p>
          Cookies and browser storage keep you signed in. We also use browser storage for drafts,
          recent research and practice activity. Some of this can stay on the device after you sign out.
          On a shared device, sign out and clear site data when you finish.
        </p>
      </Section>

      <Section title="Why we use data">
        <p>
          We use account and portfolio information to provide the service you request.
          We rely on consent for optional usage measurement and on our legitimate interest in
          keeping penKeep reliable and preventing abuse for security checks and troubleshooting.
          These checks can involve IP addresses, requested pages and error logs even when measurement is off.
        </p>
      </Section>

      <Section title="How long we keep it">
        <p>
          We keep your saved work while you use your account and your waitlist email while you’re waiting for access.
          You can request deletion. We may need to keep some records longer to meet legal obligations
          or resolve disputes.
        </p>
        <p>
          A daily cleanup removes usage records older than 90 days from the first visit.
          This limit applies to the browser ID and its activity, not to your saved work or service logs.
        </p>
      </Section>

      <Section title="Your rights">
        <p>
          Email <a className={link} href="mailto:privacy@penkeep.io">privacy@penkeep.io</a> to request a copy,
          correction, export or deletion of your data, or to object to or restrict how we use it.
          We may ask you to verify your identity first.
        </p>
        <p>
          You can also contact your local data protection authority. In the UK, you can{" "}
          <a className={link} href="https://ico.org.uk/make-a-complaint/">raise a concern with the ICO</a>.
        </p>
      </Section>
    </main>
  );
}

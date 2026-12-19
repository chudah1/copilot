import Link from "next/link";
import { UsagePreferences } from "@/components/usage-choice";
import { REGISTRATION_OPEN } from "@/lib/registration";
import { PenKeepMark } from "./mark";

export function MarketingFooter() {
  const sections = [
    {
      title: "Product",
      links: [
        { label: "How it works", href: "/#how-it-works" },
        { label: "Pricing", href: "/pricing" },
        { label: "Why penKeep", href: "/blog" },
      ],
    },
    {
      title: "Use penKeep",
      links: [
        { label: REGISTRATION_OPEN ? "Create account" : "Join waitlist", href: "/register" },
        { label: "Research a company", href: "/research" },
        { label: "Business stories", href: "/stories" },
        { label: "Time Machine", href: "/time-machine" },
        { label: "Sign in", href: "/login" },
      ],
    },
    {
      title: "Help",
      links: [
        { label: "Privacy requests", href: "mailto:privacy@penkeep.io" },
        { label: "FAQ", href: "/faq" },
        { label: "Refunds", href: "/refunds" },
        { label: "Security", href: "/security" },
      ],
    },
  ] as const;

  return (
    <footer className="border-t bg-white text-sm">
      <div className="mx-auto grid max-w-7xl grid-cols-2 gap-8 px-6 py-12 sm:grid-cols-3 lg:grid-cols-[1.6fr_1fr_1fr_1fr] lg:px-10">
        <div className="col-span-full lg:col-span-1">
          <Link className="wordmark flex items-center gap-2 text-primary" href="/">
            <PenKeepMark size={22} /> penKeep
          </Link>
          <p className="mt-4 max-w-64 leading-relaxed text-muted-foreground">
            Research and record keeping. Not financial advice.
          </p>
          <UsagePreferences />
        </div>
        {sections.map(({ title, links }) => (
          <div key={title}>
            <p className="mb-3 font-semibold">{title}</p>
            {links.map(({ label, href }) => (
              <Link key={label} href={href} className="block w-fit py-2 text-muted-foreground hover:text-primary hover:underline">{label}</Link>
            ))}
          </div>
        ))}
      </div>
    </footer>
  );
}

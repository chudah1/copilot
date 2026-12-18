"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, BookOpenText, BriefcaseBusiness, Menu, Search, X } from "lucide-react";
import useSWR from "swr";
import { useAuth } from "@/lib/auth";
import { fetcher } from "@/lib/api";
import { positionMonitoringHref } from "@/lib/position-links";
import type { PortfolioPulse } from "@/types";
import { MarketingNav } from "@/app/_mkt/nav";
import { PenKeepMark } from "@/app/_mkt/mark";

const NAV_LINKS = [
  { href: "/dashboard", label: "Portfolio" },
  { href: "/research", label: "Research" },
  { href: "/digests", label: "Digests" },
  { href: "/settings", label: "Settings" },
];


export function Navbar() {
  const { logout, isAuthenticated, isLoading } = useAuth();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const showAuthenticatedNav = !isLoading && isAuthenticated;

  const { data: pulse } = useSWR<PortfolioPulse>(
    showAuthenticatedNav ? "/api/portfolio/pulse" : null,
    fetcher,
    { refreshInterval: 60 * 1000 }
  );
  const evidencePulses = pulse?.pulses.filter(
    (item) => item.has_thesis && item.pulse_basis === "evidence" && item.pulse_status !== "intact",
  ) ?? [];
  const alertCount = evidencePulses.length;
  const decisionCount = evidencePulses.filter((item) => item.pulse_status === "review").length;
  const reviewCount = decisionCount > 0 ? decisionCount : alertCount;
  const primaryReviewPulse = evidencePulses.reduce<(typeof evidencePulses)[number] | null>(
    (highest, item) => !highest || item.urgency_score > highest.urgency_score ? item : highest,
    null,
  );
  const alertsHref = primaryReviewPulse
    ? positionMonitoringHref(primaryReviewPulse.ticker)
    : "/dashboard#positions";
  const reviewStatus = decisionCount > 0
    ? `${decisionCount} decision${decisionCount === 1 ? "" : "s"} waiting`
    : alertCount > 0
      ? `${alertCount} change${alertCount === 1 ? "" : "s"} waiting`
    : "All clear";
  const mobileLinks = [
    { href: "/dashboard", label: "Portfolio", icon: BriefcaseBusiness },
    { href: "/research", label: "Research", icon: Search },
    { href: alertsHref, label: "Review", icon: Bell, count: reviewCount },
    { href: "/digests", label: "Digests", icon: BookOpenText },
  ];

  if (!showAuthenticatedNav) return <MarketingNav />;

  return (
    <>
      <nav aria-label="Main" className="sticky top-0 z-40 border-b border-border/75 bg-[#fcf8ee] font-[family-name:var(--font-geist)] text-sm text-[#253c30]"
        onKeyDown={event => { if (event.key === "Escape") setOpen(false); }}>
        <div className="mx-auto flex h-16 max-w-[1540px] items-center justify-between gap-4 px-4 sm:h-[76px] sm:px-8">
          <Link href="/dashboard" className="flex items-center gap-2" onClick={() => setOpen(false)}>
            <PenKeepMark size={24} />
            <span className="wordmark">penKeep</span>
          </Link>
          <button className="grid size-11 place-items-center md:hidden" aria-expanded={open} aria-controls="app-menu"
            aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>
            {open ? <X /> : <Menu />}
          </button>
          <div id="app-menu" className={`${open ? "flex" : "hidden"} absolute inset-x-0 top-full max-h-[70dvh] flex-col overflow-auto border-b border-border bg-[#fcf8ee] px-5 pb-3 md:static md:flex md:flex-1 md:flex-row md:items-center md:gap-5 md:overflow-visible md:border-0 md:p-0 lg:gap-8`}>
            {NAV_LINKS.map(({ href, label }) => (
              <Link key={href} href={href} onClick={() => setOpen(false)}
                aria-current={pathname === href || pathname.startsWith(href + "/") ? "page" : undefined}
                className="py-3 underline-offset-[6px] md:first:ml-auto hover:underline aria-[current=page]:font-medium aria-[current=page]:underline">
                {label}
              </Link>
            ))}
            <Link href={alertsHref} aria-label={`Review: ${reviewStatus}`} title={reviewStatus} onClick={() => setOpen(false)}
              className="flex items-center gap-2 py-3 hover:underline md:ml-auto">
              <Bell size={16} /> Review
              {reviewCount > 0 && <span className="rounded-full bg-amber-100 px-2 text-xs leading-5 text-amber-950">{reviewCount}</span>}
            </Link>
            <button onClick={() => { setOpen(false); logout(); }} className="py-3 text-left text-muted-foreground hover:underline">Sign out</button>
          </div>
        </div>
      </nav>
        <div className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-[#fcf8ee] px-2 pb-[max(0.45rem,env(safe-area-inset-bottom))] pt-2 md:hidden">
          <div className="mx-auto grid max-w-md grid-cols-4">
            {mobileLinks.map(({ href, label, icon: Icon, count }) => {
              const active = pathname === href.split("?")[0] ||
                (label === "Research" && pathname.startsWith("/research")) ||
                (label === "Digests" && pathname.startsWith("/digests"));
              return (
                <Link
                  key={label}
                  href={href}
                  aria-label={label === "Review" ? `Review: ${reviewStatus}` : label}
                  className={`relative flex min-h-12 flex-col items-center justify-center gap-1 px-1 text-xs transition-colors ${
                    active ? "text-primary" : "text-muted-foreground"
                  }`}
                >
                  <span className="relative">
                    <Icon className="h-[18px] w-[18px]" strokeWidth={active ? 2.1 : 1.7} />
                    {count && count > 0 ? (
                      <span className="absolute -right-2.5 -top-1.5 inline-flex min-w-4 items-center justify-center rounded-full border border-amber-600/20 bg-amber-600/12 px-1 text-[8px] leading-4 text-amber-900">
                        {count}
                      </span>
                    ) : null}
                  </span>
                  <span>{label}</span>
                </Link>
              );
            })}
          </div>
        </div>
    </>
  );
}

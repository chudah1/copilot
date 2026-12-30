"use client";

import { useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { evidenceQueue } from "@/lib/portfolio-overview";
import { cleanTicker } from "@/components/portfolio/position-card";
import { Menu } from "@base-ui/react/menu";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, ChevronRight, X, BookOpenText, BriefcaseBusiness, CircleUserRound, NotebookPen, Search, Settings, LogOut } from "lucide-react";
import useSWR from "swr";
import { useAuth } from "@/lib/auth";
import { fetcher } from "@/lib/api";
import { useDashboardOverview } from "@/lib/dashboard-overview";
import { positionMonitoringHref } from "@/lib/position-links";
import type { PortfolioPulse, HoldingPulse } from "@/types";
import { MarketingNav } from "@/app/_mkt/nav";
import { PenKeepMark } from "@/app/_mkt/mark";

const NAV_LINKS = [
  { href: "/dashboard", label: "Portfolio" },
  { href: "/research", label: "Research" },
  { href: "/journal", label: "Journal" },
  { href: "/digests", label: "Digests" },
];


function ReviewMenu({ items, loading, failed, retry, mobile = false }: {
  items: HoldingPulse[];
  loading: boolean;
  failed: boolean;
  retry: () => void;
  mobile?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const count = items.length;
  const status = failed ? "Couldn’t refresh" : loading ? "Loading" : count
    ? `${count} position${count === 1 ? "" : "s"} with updates` : "No updates to review";

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger aria-label={`Review: ${status}`}
        className={mobile
          ? "flex min-h-12 flex-col items-center justify-center gap-1 text-xs text-muted-foreground data-[popup-open]:text-primary"
          : "hidden items-center gap-2 py-3 text-muted-foreground hover:text-primary data-[popup-open]:text-primary md:flex"}>
        <span className="relative">
          <Bell size={18} strokeWidth={1.7} />
          {count > 0 && <span className="absolute -right-3 -top-2 min-w-4 rounded-full bg-primary px-1 text-center text-[10px] leading-4 text-white">{count}</span>}
        </span>
        <span className={count && !mobile ? "ml-1.5" : undefined}>Review</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner side={mobile ? "top" : "bottom"} sideOffset={12} align={mobile ? "center" : "end"}
          collisionPadding={12} className="z-[60]">
          <Popover.Popup className="w-[min(23rem,calc(100vw-24px))] overflow-hidden rounded-xl border bg-popover text-sm shadow-lg outline-none">
            <div className="flex items-center justify-between pl-5 pr-2 py-1.5">
              <Popover.Title className="text-base font-semibold">Evidence to review</Popover.Title>
              <Popover.Close aria-label="Close reviews" className="grid size-11 place-items-center rounded-lg text-muted-foreground hover:bg-muted"><X size={18} /></Popover.Close>
            </div>
            {failed ? (
              <div role="alert" className="border-t px-5 py-3">
                Couldn’t refresh reviews. <button onClick={retry} className="font-medium text-primary underline">Try again</button>
              </div>
            ) : loading ? <p role="status" className="px-5 pb-5">Loading reviews…</p> : !count ? (
              <p className="px-5 pb-5 leading-relaxed text-muted-foreground">No evidence is waiting for review. When an update challenges a reason you’ve saved, you’ll see it here.</p>
            ) : null}
            {!!count && (
              <ul className="max-h-[min(55dvh,28rem)] divide-y overflow-y-auto overscroll-contain border-t">
                {items.map(item => (
                  <li key={item.holding_id}>
                    <Link href={positionMonitoringHref(item.ticker)} onClick={() => setOpen(false)}
                      className="flex items-center justify-between gap-4 px-5 py-4 hover:bg-muted focus-visible:-outline-offset-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-x-3">
                          <span className="font-semibold">{cleanTicker(item.ticker)}</span>
                          <span className={item.pulse_status === "review" ? "text-red-700" : "text-amber-800"}>
                            {item.pulse_status === "review" ? "Decision needed" : "Worth a look"}
                          </span>
                        </div>
                        <p className="mt-1 line-clamp-2 break-words text-muted-foreground">{item.assumption_label || item.latest_event_summary || item.name}</p>
                      </div>
                      <ChevronRight size={17} className="shrink-0 text-muted-foreground" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function Navbar() {
  const { logout, isAuthenticated, isLoading } = useAuth();
  const pathname = usePathname();
  const showAuthenticatedNav = !isLoading && isAuthenticated;

  const onDashboard = pathname === "/dashboard";
  const overview = useDashboardOverview({ enabled: showAuthenticatedNav && onDashboard, refreshInterval: 60_000 });
  const standalone = useSWR<PortfolioPulse>(
    showAuthenticatedNav && !onDashboard ? "/api/portfolio/pulse" : null,
    fetcher,
    { refreshInterval: 60_000 }
  );
  const pulse = onDashboard ? overview.data?.pulse : standalone.data;
  const { error, mutate } = onDashboard ? overview : standalone;
  const reviews = {
    items: evidenceQueue(pulse?.pulses ?? []),
    loading: !pulse,
    failed: Boolean(error),
    retry: () => { void mutate(); },
  };
  const mobileLinks = [
    { href: "/dashboard", label: "Portfolio", icon: BriefcaseBusiness },
    { href: "/research", label: "Research", icon: Search },
    { label: "Review" },
    { href: "/journal", label: "Journal", icon: NotebookPen },
    { href: "/digests", label: "Digests", icon: BookOpenText },
  ];

  if (!showAuthenticatedNav) return <MarketingNav />;

  return (
    <>
      <nav aria-label="Main" className="sticky top-0 z-40 border-b bg-card text-sm">
        <div className="mx-auto flex h-16 max-w-7xl items-center gap-6 px-4 sm:h-[72px] sm:gap-10 sm:px-8">
          <Link href="/dashboard" className="wordmark flex items-center gap-2 text-primary">
            <PenKeepMark size={24} /> penKeep
          </Link>
          <div className="hidden h-full gap-7 md:flex">
            {NAV_LINKS.map(({ href, label }) => (
              <Link key={href} href={href}
                aria-current={pathname === href || pathname.startsWith(href + "/") ? "page" : undefined}
                className="flex items-center border-b-2 border-transparent pt-0.5 font-medium text-muted-foreground hover:text-foreground aria-[current=page]:border-primary aria-[current=page]:text-primary">
                {label}
              </Link>
            ))}
          </div>
          <div className="ml-auto flex items-center gap-5">
            <ReviewMenu {...reviews} />
            <Menu.Root>
              <Menu.Trigger aria-label="Account menu" className="grid size-11 place-items-center rounded-full text-primary hover:bg-muted data-[popup-open]:bg-muted">
                <CircleUserRound size={24} strokeWidth={1.6} />
              </Menu.Trigger>
              <Menu.Portal>
                <Menu.Positioner align="end" sideOffset={6} className="z-50">
                  <Menu.Popup className="w-48 rounded-lg border bg-popover p-1.5 text-sm shadow-lg outline-none">
                    <Menu.LinkItem closeOnClick render={<Link href="/settings" />}
                      className="flex items-center gap-3 rounded-md px-3 py-3 data-highlighted:bg-muted">
                      <Settings size={17} /> Settings
                    </Menu.LinkItem>
                    <Menu.Item onClick={() => void logout()} className="flex cursor-pointer items-center gap-3 rounded-md px-3 py-3 data-highlighted:bg-muted">
                      <LogOut size={17} /> Sign out
                    </Menu.Item>
                  </Menu.Popup>
                </Menu.Positioner>
              </Menu.Portal>
            </Menu.Root>
          </div>
        </div>
      </nav>
      <nav aria-label="Mobile" className="fixed inset-x-0 bottom-0 z-50 border-t border-border bg-card px-2 pb-[max(0.45rem,env(safe-area-inset-bottom))] pt-2 md:hidden">
          <div className="mx-auto grid max-w-md grid-cols-5">
            {mobileLinks.map(({ href, label, icon: Icon }) => {
              if (!href || !Icon) return <ReviewMenu key={label} mobile {...reviews} />;
              const active = pathname === href || pathname.startsWith(href + "/");
              return (
                <Link
                  key={label}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={`relative flex min-h-12 flex-col items-center justify-center gap-1 px-1 text-xs transition-colors ${
                    active ? "text-primary" : "text-muted-foreground"
                  }`}
                >
                  <span className="relative">
                    <Icon className="h-[18px] w-[18px]" strokeWidth={active ? 2.1 : 1.7} />
                  </span>
                  <span>{label}</span>
                </Link>
              );
            })}
          </div>
      </nav>
    </>
  );
}
